#include <Arduino.h>
#include <ArduinoJson.h>
#include <ArduinoMqttClient.h>
#include <DNSServer.h>
#include <Preferences.h>
#include <WebServer.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <esp_system.h>
#include <time.h>

#if __has_include("edgefleet_secrets.h")
#include "edgefleet_secrets.h"
#else
#define EDGEFLEET_ROOT_CA_CERT ""
#endif

#ifndef EDGEFLEET_DEVICE_ID
#error "Set EDGEFLEET_DEVICE_ID to the registered device ID."
#endif

#ifndef EDGEFLEET_API_BASE_URL
#error "Set EDGEFLEET_API_BASE_URL to an HTTPS EdgeFleet API URL."
#endif

#ifndef EDGEFLEET_FIRMWARE_VERSION
#define EDGEFLEET_FIRMWARE_VERSION "0.1.0"
#endif

static const char *SETUP_SSID_PREFIX = "EdgeFleet-Setup-";
static const char *MQTT_CA_CERT = EDGEFLEET_ROOT_CA_CERT;
static const uint8_t LED_PIN = 2;
static const uint8_t ULTRASONIC_TRIGGER_PIN = 5;
static const uint8_t ULTRASONIC_ECHO_PIN = 18;
static const uint32_t SETUP_TIMEOUT_MS = 10UL * 60UL * 1000UL;
static const uint32_t HEARTBEAT_INTERVAL_MS = 30000UL;
static const uint32_t DEFAULT_TELEMETRY_INTERVAL_MS = 5000UL;
static const uint32_t MIN_TELEMETRY_INTERVAL_MS = 1000UL;
static const uint32_t MAX_TELEMETRY_INTERVAL_MS = 3600000UL;

Preferences preferences;
WebServer setupServer(80);
DNSServer dnsServer;
WiFiClientSecure secureNetwork;
WiFiClient plainNetwork;
Client *mqttTransport = nullptr;
MqttClient *mqtt = nullptr;

String setupPassword;
String brokerHost;
String mqttUsername;
String mqttPassword;
String wifiSsid;
String wifiPassword;
String lastCommandId;
String lastCommandStatus;
String pendingRestartCommand;
uint16_t brokerPort = 8883;
uint32_t telemetryIntervalMs = DEFAULT_TELEMETRY_INTERVAL_MS;
uint32_t lastTelemetryMs = 0;
uint32_t lastHeartbeatMs = 0;
uint32_t setupStartedAt = 0;
bool portalRunning = false;
bool mqttTls = true;
uint32_t nextPortalAttemptAt = 0;

String topicFor(const String &suffix) {
  return String("edgefleet/devices/") + EDGEFLEET_DEVICE_ID + "/" + suffix;
}

String timestampUtc() {
  time_t now = time(nullptr);
  if (now < 1700000000) {
    return "";
  }
  struct tm value;
  gmtime_r(&now, &value);
  char formatted[25];
  strftime(formatted, sizeof(formatted), "%Y-%m-%dT%H:%M:%SZ", &value);
  return String(formatted);
}

void publishJson(const String &topic, JsonDocument &document) {
  if (mqtt == nullptr || !mqtt->connected()) {
    return;
  }
  size_t size = measureJson(document);
  if (!mqtt->beginMessage(topic, size, false, 1, false)) {
    return;
  }
  serializeJson(document, *mqtt);
  mqtt->endMessage();
}

void publishStatus(const char *state) {
  JsonDocument document;
  document["protocol_version"] = 1;
  document["device_id"] = EDGEFLEET_DEVICE_ID;
  document["status"] = state;
  document["firmware_version"] = EDGEFLEET_FIRMWARE_VERSION;
  if (WiFi.status() == WL_CONNECTED) {
    document["ssid"] = WiFi.SSID();
    document["rssi_dbm"] = WiFi.RSSI();
  }
  document["timestamp"] = timestampUtc();
  publishJson(topicFor("status"), document);
}

void publishAcknowledgement(
    const String &commandId,
    const char *state,
    const JsonDocument *result = nullptr,
    const JsonDocument *error = nullptr) {
  JsonDocument document;
  document["protocol_version"] = 1;
  document["command_id"] = commandId;
  document["device_id"] = EDGEFLEET_DEVICE_ID;
  document["status"] = state;
  document["timestamp"] = timestampUtc();
  if (result != nullptr) {
    document["result"].set(*result);
  } else {
    document["result"] = nullptr;
  }
  if (error != nullptr) {
    document["error"].set(*error);
  } else {
    document["error"] = nullptr;
  }
  publishJson(topicFor("ack"), document);
  lastCommandId = commandId;
  lastCommandStatus = state;
  preferences.putString("last_cmd", commandId);
  preferences.putString("last_state", state);
}

bool connectStation(const String &ssid, const String &password, uint32_t timeoutMs) {
  WiFi.mode(WIFI_AP_STA);
  WiFi.begin(ssid.c_str(), password.c_str());
  uint32_t started = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - started < timeoutMs) {
    delay(250);
    if (portalRunning) {
      dnsServer.processNextRequest();
      setupServer.handleClient();
    }
  }
  return WiFi.status() == WL_CONNECTED;
}

String escapeHtml(const String &input) {
  String escaped;
  for (size_t i = 0; i < input.length(); i++) {
    char ch = input[i];
    if (ch == '&') escaped += F("&amp;");
    else if (ch == '<') escaped += F("&lt;");
    else if (ch == '>') escaped += F("&gt;");
    else if (ch == '"') escaped += F("&quot;");
    else escaped += ch;
  }
  return escaped;
}

String setupPage(const String &message = "") {
  String html = F("<!doctype html><meta name='viewport' content='width=device-width'>"
                  "<title>EdgeFleet setup</title><h1>Connect device</h1>");
  if (message.length()) {
    html += F("<p>");
    html += escapeHtml(message);
    html += F("</p>");
  }
  html += F("<form method='post' action='/configure'>"
            "<label>Wi-Fi network <select name='ssid'>");
  int count = WiFi.scanNetworks();
  for (int i = 0; i < count; i++) {
    String ssid = WiFi.SSID(i);
    html += F("<option value='");
    html += escapeHtml(ssid);
    html += F("'>");
    html += escapeHtml(ssid);
    html += F(" (");
    html += String(WiFi.RSSI(i));
    html += F(" dBm)</option>");
  }
  html += F("</select></label><p><label>Wi-Fi password "
            "<input name='password' type='password' autocomplete='new-password'></label></p>"
            "<p><label>One-time provisioning token "
            "<input name='provisioning_token' type='password'></label></p>"
            "<button type='submit'>Connect and register</button></form>");
  return html;
}

void handlePortalConfigure() {
  String requestedSsid = setupServer.arg("ssid");
  String submittedPassword = setupServer.arg("password");
  String provisioningToken = setupServer.arg("provisioning_token");
  if (requestedSsid.isEmpty() || requestedSsid.length() > 32) {
    setupServer.send(400, "text/html", setupPage("Choose a valid network."));
    return;
  }

  String previousSsid = wifiSsid;
  String previousPassword = wifiPassword;
  bool connected = connectStation(requestedSsid, submittedPassword, 45000UL);
  if (!connected) {
    if (!previousSsid.isEmpty()) {
      connectStation(previousSsid, previousPassword, 20000UL);
    }
    setupServer.send(400, "text/html", setupPage("Connection failed; saved settings were kept."));
    return;
  }

  wifiSsid = requestedSsid;
  wifiPassword = submittedPassword;
  preferences.putString("wifi_ssid", wifiSsid);
  preferences.putString("wifi_pass", wifiPassword);

  if (mqttUsername.isEmpty() && provisioningToken.isEmpty()) {
    setupServer.send(400, "text/html", setupPage("A one-time EdgeFleet provisioning token is required."));
    return;
  }
  if (!provisioningToken.isEmpty() && !claimRegistration(provisioningToken)) {
    setupServer.send(502, "text/html", setupPage("Wi-Fi connected, but registration failed. Re-enter the one-time token."));
    return;
  }
  setupServer.send(200, "text/html", F("<h1>EdgeFleet device connected</h1>"));
  delay(500);
  stopSetupPortal();
  connectBroker();
}

void startSetupPortal() {
  if (portalRunning) {
    return;
  }
  uint8_t randomBytes[12];
  esp_fill_random(randomBytes, sizeof(randomBytes));
  const char alphabet[] = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789";
  setupPassword = "";
  for (size_t i = 0; i < sizeof(randomBytes); i++) {
    setupPassword += alphabet[randomBytes[i] % (sizeof(alphabet) - 1)];
  }
  String suffix = WiFi.macAddress();
  suffix.replace(":", "");
  WiFi.mode(WIFI_AP_STA);
  String apName = String(SETUP_SSID_PREFIX) + suffix.substring(suffix.length() - 6);
  if (!WiFi.softAP(apName.c_str(), setupPassword.c_str())) {
    Serial.println("Unable to start the local setup access point.");
    return;
  }
  dnsServer.start(53, "*", WiFi.softAPIP());
  setupServer.on("/", HTTP_GET, []() {
    setupServer.send(200, "text/html", setupPage());
  });
  setupServer.on("/configure", HTTP_POST, handlePortalConfigure);
  setupServer.onNotFound([]() {
    setupServer.sendHeader("Location", "/", true);
    setupServer.send(302, "text/plain", "");
  });
  setupServer.begin();
  portalRunning = true;
  setupStartedAt = millis();
  Serial.printf("Setup network: %s\n", apName.c_str());
  Serial.printf("Setup password (one-time display): %s\n", setupPassword.c_str());
  Serial.printf("Setup page: http://%s/\n", WiFi.softAPIP().toString().c_str());
}

void stopSetupPortal() {
  if (!portalRunning) {
    return;
  }
  setupServer.stop();
  dnsServer.stop();
  WiFi.softAPdisconnect(true);
  portalRunning = false;
}

bool claimRegistration(const String &provisioningToken) {
  if (strlen(MQTT_CA_CERT) == 0) {
    Serial.println("Provisioning requires a configured API CA certificate.");
    return false;
  }
  WiFiClientSecure apiClient;
  apiClient.setCACert(MQTT_CA_CERT);
  String apiHost = String(EDGEFLEET_API_BASE_URL);
  apiHost.replace("https://", "");
  int slash = apiHost.indexOf('/');
  if (slash >= 0) apiHost = apiHost.substring(0, slash);
  if (!apiClient.connect(apiHost.c_str(), 443)) {
    return false;
  }

  JsonDocument request;
  request["device_id"] = EDGEFLEET_DEVICE_ID;
  request["provisioning_token"] = provisioningToken;
  request["firmware_version"] = EDGEFLEET_FIRMWARE_VERSION;
  String body;
  serializeJson(request, body);
  apiClient.printf(
      "POST /api/device-auth/claim HTTP/1.1\r\nHost: %s\r\n"
      "Content-Type: application/json\r\nConnection: close\r\nContent-Length: %u\r\n\r\n%s",
      apiHost.c_str(),
      static_cast<unsigned>(body.length()),
      body.c_str());

  String response;
  uint32_t started = millis();
  while (apiClient.connected() && millis() - started < 10000UL) {
    while (apiClient.available()) response += static_cast<char>(apiClient.read());
    delay(10);
  }
  apiClient.stop();
  int bodyStart = response.indexOf("\r\n\r\n");
  if (bodyStart < 0 || !response.startsWith("HTTP/1.1 200")) {
    return false;
  }
  JsonDocument result;
  if (deserializeJson(result, response.substring(bodyStart + 4))) {
    return false;
  }
  if (result["device_id"] != EDGEFLEET_DEVICE_ID) {
    return false;
  }
  brokerHost = result["mqtt_host"].as<String>();
  brokerPort = result["mqtt_port"].as<uint16_t>();
  mqttTls = result["mqtt_tls"].as<bool>();
  mqttUsername = result["mqtt_username"].as<String>();
  mqttPassword = result["mqtt_password"].as<String>();
  preferences.putString("mqtt_host", brokerHost);
  preferences.putUShort("mqtt_port", brokerPort);
  preferences.putBool("mqtt_tls", mqttTls);
  preferences.putString("mqtt_user", mqttUsername);
  preferences.putString("mqtt_pass", mqttPassword);
  return true;
}

bool connectBroker() {
  if (WiFi.status() != WL_CONNECTED || brokerHost.isEmpty() || mqttUsername.isEmpty()) {
    return false;
  }
  if (time(nullptr) < 1700000000) {
    configTime(0, 0, "pool.ntp.org", "time.nist.gov");
    uint32_t started = millis();
    while (time(nullptr) < 1700000000 && millis() - started < 10000UL) {
      delay(250);
    }
    if (time(nullptr) < 1700000000) {
      return false;
    }
  }
  if (mqtt == nullptr) {
    if (mqttTls) {
      secureNetwork.setCACert(MQTT_CA_CERT);
      mqttTransport = &secureNetwork;
    } else {
      mqttTransport = &plainNetwork;
    }
    mqtt = new MqttClient(*mqttTransport);
  }
  mqtt->setId(EDGEFLEET_DEVICE_ID);
  mqtt->setUsernamePassword(mqttUsername, mqttPassword);
  if (!mqtt->connect(brokerHost.c_str(), brokerPort)) {
    return false;
  }
  mqtt->onMessage(handleMqttMessage);
  mqtt->subscribe(topicFor("commands"), 1);
  publishStatus("online");

  if (!pendingRestartCommand.isEmpty()) {
    publishAcknowledgement(pendingRestartCommand, "SUCCESS");
    preferences.remove("restart_cmd");
    pendingRestartCommand = "";
  }
  return true;
}

bool publishTelemetry() {
  if (!mqtt || !mqtt->connected()) return false;
  digitalWrite(ULTRASONIC_TRIGGER_PIN, LOW);
  delayMicroseconds(2);
  digitalWrite(ULTRASONIC_TRIGGER_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(ULTRASONIC_TRIGGER_PIN, LOW);
  unsigned long duration = pulseIn(ULTRASONIC_ECHO_PIN, HIGH, 30000UL);
  if (duration == 0) return false;
  float distanceCm = duration * 0.0343f / 2.0f;
  JsonDocument document;
  document["distance"] = distanceCm;
  document["unit"] = "cm";
  publishJson(topicFor("telemetry"), document);
  return true;
}

bool commandExpired(JsonDocument &document) {
  time_t now = time(nullptr);
  uint64_t expiry = document["expires_at_epoch"] | 0ULL;
  return now < 1700000000 || expiry == 0 || static_cast<uint64_t>(now) > expiry;
}

void handleMqttMessage(int messageSize) {
  String topic = mqtt->messageTopic();
  String body;
  while (mqtt->available()) body += static_cast<char>(mqtt->read());
  if (topic != topicFor("commands")) return;

  JsonDocument command;
  if (deserializeJson(command, body) ||
      command["protocol_version"] != 1 ||
      command["device_id"] != EDGEFLEET_DEVICE_ID) {
    return;
  }
  String commandId = command["command_id"].as<String>();
  String action = command["action"].as<String>();
  if (commandId.isEmpty() || commandExpired(command)) {
    return;
  }

  if (commandId == lastCommandId) {
    publishAcknowledgement(commandId, lastCommandStatus.c_str());
    return;
  }
  lastCommandId = commandId;
  lastCommandStatus = "RECEIVED";
  preferences.putString("last_cmd", lastCommandId);
  preferences.putString("last_state", lastCommandStatus);
  publishAcknowledgement(commandId, "RECEIVED");
  publishAcknowledgement(commandId, "EXECUTING");

  JsonObjectConst payload = command["payload"].as<JsonObjectConst>();
  if (action == "led") {
    String state = payload["state"].as<String>();
    if (state != "ON" && state != "OFF") {
      publishFailure(commandId, "INVALID_PAYLOAD", "LED state must be ON or OFF");
      return;
    }
    digitalWrite(LED_PIN, state == "ON" ? HIGH : LOW);
    JsonDocument result;
    result["led_state"] = state;
    publishAcknowledgement(commandId, "SUCCESS", &result);
  } else if (action == "set_interval" || action == "configure_sensor") {
    uint32_t interval = payload["interval_ms"] | 0UL;
    if (interval < MIN_TELEMETRY_INTERVAL_MS || interval > MAX_TELEMETRY_INTERVAL_MS ||
        (action == "configure_sensor" && payload["sensor"] != "ultrasonic")) {
      publishFailure(commandId, "INVALID_CONFIGURATION", "Unsupported interval or sensor");
      return;
    }
    telemetryIntervalMs = interval;
    preferences.putUInt("interval_ms", telemetryIntervalMs);
    JsonDocument result;
    result["interval_ms"] = telemetryIntervalMs;
    if (action == "configure_sensor") result["sensor"] = "ultrasonic";
    publishAcknowledgement(commandId, "SUCCESS", &result);
  } else if (action == "restart") {
    pendingRestartCommand = commandId;
    preferences.putString("restart_cmd", commandId);
    mqtt->poll();
    delay(250);
    ESP.restart();
  } else if (action == "configure_wifi") {
    handleRemoteWifi(commandId, payload);
  } else {
    publishFailure(commandId, "UNSUPPORTED_ACTION", "Action is not registered in firmware");
  }
}

void publishFailure(
    const String &commandId,
    const char *code,
    const char *message) {
  JsonDocument error;
  error["code"] = code;
  error["message"] = message;
  publishAcknowledgement(commandId, "FAILED", nullptr, &error);
}

void handleRemoteWifi(const String &commandId, JsonObjectConst payload) {
  String newSsid = payload["ssid"].as<String>();
  String newPassword = payload["password"].as<String>();
  if (newSsid.isEmpty() || newSsid.length() > 32 || newPassword.length() < 8 ||
      newPassword.length() > 63) {
    publishFailure(commandId, "INVALID_CONFIGURATION", "Invalid Wi-Fi settings");
    return;
  }

  String oldSsid = wifiSsid;
  String oldPassword = wifiPassword;
  if (mqtt) mqtt->stop();
  bool connected = connectStation(
      newSsid,
      newPassword,
      static_cast<uint32_t>(45UL * 1000UL));
  if (connected) {
    if (connectBroker()) {
      wifiSsid = newSsid;
      wifiPassword = newPassword;
      preferences.putString("wifi_ssid", wifiSsid);
      preferences.putString("wifi_pass", wifiPassword);
      publishStatus("wifi_connected");
      publishAcknowledgement(commandId, "SUCCESS");
      return;
    }
  }

  bool rolledBack = !oldSsid.isEmpty() && connectStation(oldSsid, oldPassword, 30000UL);
  if (rolledBack) {
    wifiSsid = oldSsid;
    wifiPassword = oldPassword;
    connectBroker();
    publishFailure(commandId, "WIFI_CONFIG_FAILED", "New network failed; previous settings restored");
    return;
  }
  startSetupPortal();
}

void loopSetupPortal() {
  dnsServer.processNextRequest();
  setupServer.handleClient();
  if (millis() - setupStartedAt > SETUP_TIMEOUT_MS) {
    stopSetupPortal();
    nextPortalAttemptAt = millis() + 60000UL;
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_PIN, OUTPUT);
  pinMode(ULTRASONIC_TRIGGER_PIN, OUTPUT);
  pinMode(ULTRASONIC_ECHO_PIN, INPUT);
  preferences.begin("edgefleet", false);

  wifiSsid = preferences.getString("wifi_ssid", "");
  wifiPassword = preferences.getString("wifi_pass", "");
  brokerHost = preferences.getString("mqtt_host", "");
  brokerPort = preferences.getUShort("mqtt_port", 8883);
  mqttTls = preferences.getBool("mqtt_tls", true);
  mqttUsername = preferences.getString("mqtt_user", "");
  mqttPassword = preferences.getString("mqtt_pass", "");
  telemetryIntervalMs = preferences.getUInt("interval_ms", DEFAULT_TELEMETRY_INTERVAL_MS);
  lastCommandId = preferences.getString("last_cmd", "");
  lastCommandStatus = preferences.getString("last_state", "");
  pendingRestartCommand = preferences.getString("restart_cmd", "");

  configTime(0, 0, "pool.ntp.org", "time.nist.gov");
  if (wifiSsid.isEmpty() || !connectStation(wifiSsid, wifiPassword, 20000UL)) {
    startSetupPortal();
  } else if (!mqttUsername.isEmpty()) {
    connectBroker();
  } else {
    startSetupPortal();
  }
}

void loop() {
  if (portalRunning) loopSetupPortal();
  if (WiFi.status() != WL_CONNECTED && !portalRunning) {
    if (nextPortalAttemptAt == 0 || millis() >= nextPortalAttemptAt) {
      publishStatus("wifi_disconnected");
      startSetupPortal();
    }
  }
  if (mqtt && mqtt->connected()) {
    mqtt->poll();
    uint32_t now = millis();
    if (now - lastTelemetryMs >= telemetryIntervalMs) {
      publishTelemetry();
      lastTelemetryMs = now;
    }
    if (now - lastHeartbeatMs >= HEARTBEAT_INTERVAL_MS) {
      publishStatus("online");
      lastHeartbeatMs = now;
    }
  } else if (!portalRunning && WiFi.status() == WL_CONNECTED) {
    connectBroker();
    delay(1000);
  }
  delay(10);
}
