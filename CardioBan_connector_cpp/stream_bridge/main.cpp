#include <algorithm>
#include <atomic>
#include <charconv>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <cstdint>
#include <cstdlib>
#include <functional>
#include <iomanip>
#include <iostream>
#include <memory>
#include <mutex>
#include <optional>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <thread>
#include <type_traits>
#include <utility>
#include <variant>
#include <vector>

#include "plux_sdk_device_scanner.h"
#include "plux_sdk_legacy_device.h"

namespace {

using namespace std::chrono_literals;

struct ScanState {
  std::mutex mutex;
  std::condition_variable condition;
  plux_sdk::DiscoveredDeviceSet devices;
  std::vector<plux_sdk::ScanError> errors;
  bool completed = false;
};

struct ReplyState {
  std::mutex mutex;
  std::condition_variable condition;
  std::vector<plux_sdk::SDKMessage> terminals;
};

class Replies final {
 public:
  explicit Replies(plux_sdk::LegacyDevice& device)
      : state_(std::make_shared<ReplyState>()) {
    device.SetSdkMessageCallback(
        [state = state_](plux_sdk::SDKMessage message) {
          if (!message.terminal || !message.operation || !message.request_id ||
              !message.request_id->IsValid()) {
            return;
          }
          {
            const std::lock_guard lock(state->mutex);
            state->terminals.push_back(std::move(message));
          }
          state->condition.notify_all();
        });
  }

  plux_sdk::SDKResult Wait(plux_sdk::SDKOperation operation) {
    std::unique_lock lock(state_->mutex);
    const auto find = [&] {
      return std::find_if(
          state_->terminals.begin(), state_->terminals.end(),
          [operation](const plux_sdk::SDKMessage& message) {
            return message.operation == operation;
          });
    };

    if (!state_->condition.wait_for(lock, 45s, [&] {
          return find() != state_->terminals.end();
        })) {
      throw std::runtime_error("Timed out waiting for the PLUX SDK.");
    }

    const auto found = find();
    auto message = std::move(*found);
    state_->terminals.erase(found);
    lock.unlock();

    if (const auto* error =
            std::get_if<plux_sdk::SDKError>(&message.payload)) {
      throw std::runtime_error("PLUX operation failed: " + error->message);
    }

    const auto* succeeded =
        std::get_if<plux_sdk::OperationSucceeded>(&message.payload);
    if (succeeded == nullptr || !succeeded->result) {
      throw std::runtime_error("PLUX SDK returned no operation result.");
    }
    return std::move(*succeeded->result);
  }

  plux_sdk::SDKResult Request(
      plux_sdk::SDKOperation operation,
      const std::function<plux::ReturnCode()>& submit) {
    const plux::ReturnCode result = submit();
    if (result != plux::ReturnCode::kSuccess) {
      throw std::runtime_error(
          "PLUX request was rejected (return code " +
          std::to_string(static_cast<int>(result)) + ").");
    }
    return Wait(operation);
  }

 private:
  std::shared_ptr<ReplyState> state_;
};

struct Options {
  bool list_only = false;
  std::optional<std::string> selector;
};

std::string Trim(std::string value) {
  const auto first = value.find_first_not_of(" \t\r\n");
  if (first == std::string::npos) {
    return {};
  }
  const auto last = value.find_last_not_of(" \t\r\n");
  return value.substr(first, last - first + 1);
}

std::string Lowercase(std::string value) {
  std::transform(value.begin(), value.end(), value.begin(),
                 [](unsigned char character) {
                   if (character >= 'A' && character <= 'Z') {
                     return static_cast<char>(character - 'A' + 'a');
                   }
                   return static_cast<char>(character);
                 });
  return value;
}

std::string LabelAsHex(const std::vector<std::uint8_t>& label) {
  std::ostringstream result;
  result << std::hex << std::setfill('0');
  for (const std::uint8_t byte : label) {
    result << std::setw(2) << static_cast<unsigned int>(byte);
  }
  return result.str();
}

std::vector<plux_sdk::DiscoveredDevice> ScanForCardioBanBle() {
  auto state = std::make_shared<ScanState>();
  plux_sdk::DeviceScanner scanner;

  if (scanner.SetDeviceFoundCallback([](plux_sdk::DiscoveredDevice) {}) !=
          plux::ReturnCode::kSuccess ||
      scanner.SetScanEndedCallback(
          [state](plux_sdk::DiscoveredDeviceSet devices) {
            {
              const std::lock_guard lock(state->mutex);
              state->devices = std::move(devices);
              state->completed = true;
            }
            state->condition.notify_all();
          }) != plux::ReturnCode::kSuccess ||
      scanner.SetScanErrorCallback(
          [state](plux_sdk::ScanError error) {
            const std::lock_guard lock(state->mutex);
            state->errors.push_back(std::move(error));
          }) != plux::ReturnCode::kSuccess) {
    throw std::runtime_error("Could not configure the PLUX device scanner.");
  }

  const plux_sdk::DeviceTypeFilter filter{
      std::set<plux_sdk::DeviceType>{plux_sdk::DeviceType::kCardioBan}};
  if (scanner.Start(10s, filter) != plux::ReturnCode::kSuccess) {
    throw std::runtime_error("The PLUX SDK did not start device discovery.");
  }

  std::unique_lock lock(state->mutex);
  if (!state->condition.wait_for(lock, 15s,
                                 [&] { return state->completed; })) {
    lock.unlock();
    scanner.Stop();
    throw std::runtime_error("CardioBAN BLE discovery timed out.");
  }

  std::vector<plux_sdk::DiscoveredDevice> devices;
  for (const auto& device : state->devices) {
    if (device.transport == plux_sdk::ScanTransport::kBle &&
        device.device_type == plux_sdk::DeviceType::kCardioBan) {
      devices.push_back(device);
    }
  }
  for (const auto& error : state->errors) {
    std::cerr << "Scanner warning (code "
              << static_cast<int>(error.code) << "): " << error.context
              << '\n';
  }
  return devices;
}

bool MatchesSelector(const plux_sdk::DiscoveredDevice& device,
                     std::string_view selector) {
  const std::string target = Lowercase(Trim(std::string(selector)));
  if (target.empty()) {
    return false;
  }
  const std::vector<std::string> identifiers{
      device.name, device.address, device.ble_serial, LabelAsHex(device.ble_label)};
  return std::any_of(identifiers.begin(), identifiers.end(),
                     [&target](const std::string& identifier) {
                       return !identifier.empty() &&
                              Lowercase(identifier) == target;
                     });
}

void PrintDevices(const std::vector<plux_sdk::DiscoveredDevice>& devices) {
  if (devices.empty()) {
    std::cout << "No CardioBAN BLE devices were discovered.\n";
    return;
  }
  for (std::size_t index = 0; index < devices.size(); ++index) {
    const auto& device = devices[index];
    std::cout << index + 1 << ". name: "
              << (device.name.empty() ? "(not advertised)" : device.name)
              << "\n   BLE serial: "
              << (device.ble_serial.empty() ? "(not advertised)"
                                             : device.ble_serial)
              << "\n   BLE label (hex): "
              << (device.ble_label.empty() ? "(not advertised)"
                                           : LabelAsHex(device.ble_label))
              << "\n   address: "
              << (device.address.empty() ? "(unavailable)" : device.address)
              << '\n';
  }
}

std::size_t ReadSelectionIndex(std::string_view prompt,
                               std::size_t selection_count) {
  while (true) {
    std::cout << prompt;
    std::string input;
    if (!std::getline(std::cin, input)) {
      throw std::runtime_error("Input ended before a selection was made.");
    }
    std::size_t selection = 0;
    const auto [end, error] =
        std::from_chars(input.data(), input.data() + input.size(), selection);
    if (error == std::errc{} && end == input.data() + input.size() &&
        selection >= 1 && selection <= selection_count) {
      return selection - 1;
    }
    std::cout << "Enter a number from 1 to " << selection_count << ".\n";
  }
}

std::size_t ReadDeviceSelection(
    const std::vector<plux_sdk::DiscoveredDevice>& devices) {
  return ReadSelectionIndex("Select the CardioBAN device number: ",
                            devices.size());
}

std::size_t SelectDevice(
    const std::vector<plux_sdk::DiscoveredDevice>& devices,
    const std::optional<std::string>& selector) {
  if (selector) {
    std::vector<std::size_t> matches;
    for (std::size_t index = 0; index < devices.size(); ++index) {
      if (MatchesSelector(devices[index], *selector)) {
        matches.push_back(index);
      }
    }
    if (matches.size() == 1) {
      return matches.front();
    }
    if (matches.size() > 1) {
      throw std::runtime_error(
          "The selector matches multiple devices. Use the interactive "
          "selection instead.");
    }
    throw std::runtime_error(
        "The selector did not match a BLE name, address, advertised serial, "
        "or advertised label. The printed sticker may not be broadcast by "
        "the device; scan without --selector and choose the device manually.");
  }
  if (devices.size() == 1) {
    return 0;
  }
  return ReadDeviceSelection(devices);
}

template <typename Constraint>
std::optional<float> MaximumAllowedValue(const Constraint& constraint) {
  return std::visit(
      [](const auto& value) -> std::optional<float> {
        using Value = std::decay_t<decltype(value)>;
        if constexpr (std::is_same_v<Value,
                                     plux_sdk::FixedNumericConstraint>) {
          return value.value;
        } else if constexpr (std::is_same_v<
                                 Value, plux_sdk::AllowedNumericValues>) {
          if (value.values.empty()) {
            return std::nullopt;
          }
          return *std::max_element(value.values.begin(), value.values.end());
        } else {
          if (value.step && *value.step > 0.0F &&
              value.maximum >= value.minimum) {
            const float intervals =
                std::floor((value.maximum - value.minimum) / *value.step);
            return value.minimum + intervals * *value.step;
          }
          return value.maximum;
        }
      },
      constraint);
}

std::optional<float> ChooseFrequency(
    const plux_sdk::SensorChannel& channel) {
  const auto maximum =
      MaximumAllowedValue(channel.supported_frequencies_hz);
  if (maximum && std::isfinite(*maximum) && *maximum > 0.0F &&
      plux_sdk::Contains(channel.supported_frequencies_hz, *maximum)) {
    return maximum;
  }
  return std::nullopt;
}

std::optional<std::int32_t> ChooseResolution(
    const plux_sdk::SensorChannel& channel) {
  const auto maximum =
      MaximumAllowedValue(channel.supported_resolutions_bits);
  if (!maximum || !std::isfinite(*maximum)) {
    return std::nullopt;
  }
  for (std::int32_t resolution = static_cast<std::int32_t>(std::floor(*maximum));
       resolution >= 1; --resolution) {
    if (plux_sdk::Contains(channel.supported_resolutions_bits,
                           static_cast<float>(resolution))) {
      return resolution;
    }
  }
  return std::nullopt;
}

std::pair<plux_sdk::Sensor, plux_sdk::SensorChannel> ChooseEcgChannel(
    const std::vector<plux_sdk::Sensor>& sensors) {
  std::vector<const plux_sdk::Sensor*> ecg_sensors;
  for (const auto& sensor : sensors) {
    if (sensor.sensor_class == plux_sdk::SensorClass::kEcg &&
        !sensor.channels.empty()) {
      ecg_sensors.push_back(&sensor);
    }
  }
  if (ecg_sensors.empty()) {
    std::ostringstream message;
    message << "The SDK reported no characterized ECG channel. Available "
               "sensors:";
    for (const auto& sensor : sensors) {
      message << "\n  port " << sensor.port << ", class "
              << static_cast<int>(sensor.sensor_class) << ", channels "
              << sensor.channels.size();
    }
    throw std::runtime_error(message.str());
  }

  const plux_sdk::Sensor* sensor = ecg_sensors.front();
  if (ecg_sensors.size() > 1) {
    std::cout << "ECG sensors:\n";
    for (std::size_t index = 0; index < ecg_sensors.size(); ++index) {
      std::cout << index + 1 << ". port " << ecg_sensors[index]->port
                << ", sensor ID " << ecg_sensors[index]->id.value << '\n';
    }
    sensor = ecg_sensors[ReadSelectionIndex(
        "Select the ECG sensor number: ", ecg_sensors.size())];
  }

  std::cout << "Channels for ECG sensor on port " << sensor->port << ":\n";
  for (std::size_t index = 0; index < sensor->channels.size(); ++index) {
    const auto& channel = sensor->channels[index];
    std::cout << index + 1 << ". " << channel.label << " ("
              << plux_sdk::ToString(channel.unit) << "), channel ID "
              << channel.id.value << '\n';
  }
  const std::size_t channel_index =
      sensor->channels.size() == 1
          ? 0
          : ReadSelectionIndex("Select the ECG channel number: ",
                               sensor->channels.size());
  return {*sensor, sensor->channels[channel_index]};
}

Options ParseOptions(int argc, char* argv[]) {
  Options options;
  for (int index = 1; index < argc; ++index) {
    const std::string_view argument(argv[index]);
    if (argument == "--help") {
      std::cout
          << "CardioBAN BLE LSL bridge\n"
             "  --list-only           Scan and display matching devices\n"
             "  --selector VALUE      Match name, address, BLE serial, or label "
             "hex\n"
             "Without --selector, a single device is selected automatically; "
             "multiple devices are listed for manual selection.\n"
             "The stream runs until Enter is pressed.\n";
      std::exit(0);
    }
    if (argument == "--list-only") {
      options.list_only = true;
      continue;
    }
    if (argument == "--selector" && index + 1 < argc) {
      options.selector = argv[++index];
      continue;
    }
    throw std::runtime_error("Unknown or incomplete command-line option.");
  }
  return options;
}

int Run(const Options& options) {
  std::cout << "Scanning for CardioBAN BLE devices for up to 10 seconds...\n";
  const auto devices = ScanForCardioBanBle();
  PrintDevices(devices);
  if (devices.empty()) {
    return 1;
  }
  if (options.list_only) {
    return 0;
  }

  const auto& selected =
      devices[SelectDevice(devices, options.selector)];
  if (selected.address.empty()) {
    throw std::runtime_error(
        "The selected BLE device did not provide a connection address.");
  }
  std::cout << "Connecting over BLE to " << selected.address << "...\n";

  auto device =
      std::make_unique<plux_sdk::LegacyDevice>(plux_sdk::ConnectionType::kBle);
  Replies replies(*device);
  replies.Request(plux_sdk::SDKOperation::kConnect,
                  [&] { return device->Connect(selected.address); });
  replies.Wait(plux_sdk::SDKOperation::kInitialize);
  if (device->GetInitializationState() !=
      plux_sdk::LegacyInitializationState::kReady) {
    throw std::runtime_error("CardioBAN initialization did not reach Ready.");
  }

  const auto capabilities = std::get<plux_sdk::LegacyDeviceCapabilities>(
      replies.Request(plux_sdk::SDKOperation::kGetCapabilities,
                      [&] { return device->GetCapabilities(); }));
  if (!capabilities.supports_acquisition) {
    throw std::runtime_error("This CardioBAN does not support acquisition.");
  }
  if (capabilities.supports_sensor_enumeration) {
    replies.Request(plux_sdk::SDKOperation::kGetSensors,
                    [&] { return device->RefreshSensors(); });
  }

  const auto sensors = std::get<std::vector<plux_sdk::Sensor>>(
      replies.Request(plux_sdk::SDKOperation::kGetCachedSensors,
                      [&] { return device->GetCachedSensors(); }));
  if (sensors.empty()) {
    throw std::runtime_error(
        "The SDK returned no characterized sensors for this CardioBAN.");
  }

  const auto [sensor, channel] = ChooseEcgChannel(sensors);
  const auto frequency = ChooseFrequency(channel);
  const auto resolution = ChooseResolution(channel);
  if (!frequency || !resolution) {
    throw std::runtime_error(
        "The selected ECG channel has no usable frequency or resolution.");
  }

  plux_sdk::RecordingConfiguration configuration;
  configuration.default_sampling_frequency_hz = *frequency;
  configuration.default_resolution_bits = *resolution;
  plux_sdk::SensorRecordingConfiguration sensor_configuration;
  sensor_configuration.sensor_id = sensor.id;
  sensor_configuration.channel_ids.push_back(channel.id);
  sensor_configuration.sampling_frequency_hz = *frequency;
  sensor_configuration.resolution_bits = *resolution;
  configuration.sensors.push_back(std::move(sensor_configuration));

  std::cout << "Starting ECG acquisition at " << *frequency << " Hz, "
            << *resolution << " bits, with the SDK's LSL output enabled.\n";
  const auto frame_count = std::make_shared<std::atomic<std::uint64_t>>(0);
  device->SetDataFrameCallback(
      [frame_count](const plux_sdk::DataFrame&) {
        frame_count->fetch_add(1, std::memory_order_relaxed);
      });
  const auto acquisition = std::get<plux_sdk::AcquisitionLayout>(
      replies.Request(plux_sdk::SDKOperation::kStartRecording,
                      [&] {
                        return device->StartAcquisition(configuration, true);
                      }));
  std::cout << "Acquisition ready. Effective LSL channels:\n";
  for (const auto& active_channel : acquisition.channels) {
    std::cout << "  " << active_channel.label << " ("
              << plux_sdk::ToString(active_channel.unit) << ")\n";
  }
  std::cout << "Start the Python LSL inlet now. Press Enter here to stop.\n";

  std::string input;
  std::getline(std::cin, input);

  replies.Request(plux_sdk::SDKOperation::kStopRecording,
                  [&] { return device->StopAcquisition(); });
  device->SetDataFrameCallback({});
  std::cout << "Stopped. SDK data frames received: "
            << frame_count->load(std::memory_order_relaxed)
            << "; LSL publication failures: "
            << device->GetLslPublishFailureCount() << '\n';
  replies.Request(plux_sdk::SDKOperation::kDisconnect,
                  [&] { return device->Disconnect(); });
  return 0;
}

}  // namespace

int main(int argc, char* argv[]) {
  try {
    return Run(ParseOptions(argc, argv));
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}
