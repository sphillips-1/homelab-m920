# TamaPoke Cat Lite footprint profile

This first build measures an offline configuration of mu-muu TamaPoke at
`ef3ce4a`. The profile keeps the pet, farm, gyms, local activities and Mega
Evolution code while replacing the network, ESP-NOW, mail, photo and phone
services with inactive implementations. The fork's menus and fonts are
still present, so this measurement does not include savings from removing
their screens, strings or fonts.

The build workflow uses the original ESP32 in Cat and reports the image's
headroom against its 1,310,720-byte OTA slot. The diagnostic compile uses a
larger temporary partition so it can report an oversized image. It does
not publish or flash a firmware image.

The Cat profile adds the ST7789 display, CST820 touch, side care buttons,
SPI SD, on-demand thumbnails and authenticated OTA with the existing saved
credentials. It uses English and a software clock. Display geometry,
farm, gyms, Mega Evolution and RAM behavior remain to be checked on Cat.

The source is licensed by mu-muu and the original contributors. See the
[upstream license](https://github.com/mu-muu/TamaPoke/blob/ef3ce4a9af1d4fc66f71c99e08ec0a4dc0b5eb0f/LICENSE).
