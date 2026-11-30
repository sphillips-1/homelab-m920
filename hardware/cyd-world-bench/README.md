# CYD World bench firmware

This branch packages the production Ant and Cat builds from the CYD World multiplayer milestone for a two-device hardware test. The dedicated OTA workflow checks the live device MAC against the bench inventory and uses the existing per-device GitHub Actions secret. It uses the established ESP32 packaging and OTA uploader. The images contain firmware, bootloaders and partition metadata. OTA uploads only the application image.
