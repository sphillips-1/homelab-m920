# TamaPoke Cat Lite footprint profile

This first build measures an offline configuration of mu-muu TamaPoke at
`ef3ce4a`. The profile keeps the pet, farm, gyms, local activities and Mega
Evolution code while replacing the network, ESP-NOW, mail, photo and phone
services with inactive implementations. The fork's menus and fonts are
still present, so this measurement does not include savings from removing
their screens, strings or fonts.

The workflow builds for the fork's original ESP32-S3 to compare against its
published image. This profile is for measurement only. Cat's ESP32 build
still needs the JC2432W328 display, touch, SD and OTA port, plus testing of
the retained features without PSRAM. Cat's app slot is 1,310,720 bytes.

The source is licensed by mu-muu and the original contributors. See the
[upstream license](https://github.com/mu-muu/TamaPoke/blob/ef3ce4a9af1d4fc66f71c99e08ec0a4dc0b5eb0f/LICENSE).
