# Retired: Goblin Village LCD-2 OTA

As of 2026-12-24, the [GoblinPet repository](https://github.com/sphillips-1/GoblinPet) owns Cat and Ant firmware, validation and OTA deployment. Use its [deployment runbook](https://github.com/sphillips-1/GoblinPet/blob/main/docs/deployment.md). The old `homelab-m920` manual OTA pipeline and private build tooling are retired. Previous workflow runs remain in GitHub history.

Do not delete the private M920 runner inputs, PlatformIO cache, firmware backups, saves, or credentials as part of source retirement; GoblinPet uses its own runner and existing private inputs. M920 monitoring dashboards remain supported independently. This change does not remove network services or shared SSO infrastructure.
