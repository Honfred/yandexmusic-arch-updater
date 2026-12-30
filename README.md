# Yandex Music Arch Updater

Неофициальный адаптер обновлений **официального Linux-клиента Яндекс Музыки** для Arch Linux, CachyOS и совместимых x86_64-дистрибутивов.

Обычный клиент скачивает `.deb` и пытается установить его через `dpkg`. На Arch этого не требуется: адаптер собирает нативный пакет и передаёт его `pacman`, не меняя привычную кнопку «Обновить».

## Требования

- Arch Linux / CachyOS (x86_64).
- Python **3.12 или новее** (проверено на Python 3.14.10).
- PyYAML (`python-yaml`), системные зависимости из команды ниже и графический агент PolicyKit.

## Установка

На Arch установите зависимости (перед этим рекомендуется обычное полное обновление системы):

```bash
sudo pacman -S --needed base-devel python python-yaml polkit alsa-lib gtk3 libnotify nss libxss libxtst xdg-utils at-spi2-core util-linux-libs libsecret
```

Скачайте или клонируйте этот репозиторий, перейдите в него. Полностью закройте Яндекс Музыку, включая трей. Запустите **от обычного пользователя**:

```bash
python adapter.py install
```

Скрипт скачает текущий официальный deb, проверит SHA-512 из официального HTTPS-манифеста, соберёт пакет `yandexmusic` и запросит пароль для установки через pacman. Если уже установлен пакет с таким именем, он будет обновлён. Если установлен другой пакет (например, `yandex-music` из AUR), сначала проверьте его и устраните конфликт вручную. Не удаляйте пользовательский профиль.

## Обновление

1. Откройте приложение, дождитесь появления кнопки «Обновить».
2. Нажмите её.
3. Подождите сборки (интерфейс может временно перестать отвечать).
4. Подтвердите установку паролем в системном окне PolicyKit. Приложение перезапустится.

Должен быть запущен графический агент PolicyKit. Процесс обновления повторно встраивает адаптер в новую сборку. Никаких изменений sudoers, подмены dpkg, запуска приложения от root или отключения проверки контрольной суммы.

### Только сборка

```bash
mkdir -p ~/packages
python adapter.py build --output ~/packages
```

Это не устанавливает пакет и не запрашивает root. Пакет находится в указанной папке. Можно проверить через `pacman -Qip` и установить вручную.

## Удаление

```bash
sudo pacman -R yandexmusic
```

Удалит приложение и адаптер одним пакетом. Настройки в `~/.config/YandexMusic` останутся. Если нужен неизменённый официальный клиент, используйте пакет соответствующего поддерживаемого дистрибутива.

## Ограничения и безопасность

- Адаптер неофициальный; Яндекс не предоставляет ему поддержку.
- Проверяется SHA-512 официального пакета по тому же HTTPS-каналу обновлений. Это не независимая криптографическая подпись издателя.
- При изменении формата манифеста, структуры ASAR или кода установщика скрипт отказывается собирать пакет. Не отключайте проверку для обхода ошибки.
- Протестирован исходный прототип на CachyOS: обновление 5.132.0 → 5.133.2 через штатную кнопку. Публичная версия отдельно собрана из реального deb 5.133.2; установка этой редакции на чистой системе ещё не проверена.
- Релизы могут менять архитектуру или внутренние механизмы обновления; совместимость будущих версий не гарантируется.
- Приложение, архивы Яндекса, музыка и какие-либо аккаунты в репозиторий не входят. Скачивание происходит на машине пользователя с официального сервера.

## Релизы

При каждом push в `main` GitHub Actions запускает тесты на Python 3.12, 3.13 и 3.14. После успешных тестов публикуется новый релиз исходников: `v0.1.0`, `v0.1.1` и далее. Неудачные запуски могут оставлять пропуски в номерах. Бинарные пакеты Яндекса к релизам не прикладываются.

## Тесты

```bash
python -m unittest discover -s tests -v
```

Тесты не требуют скачивания клиентского приложения и не используют root.

Исходный код адаптера распространяется по MIT. Само приложение принадлежит его правообладателю и распространяется на его условиях.

---

## English

An unofficial Arch Linux/CachyOS adapter for the **official Linux Yandex Music client**. It uses the official HTTPS release feed, verifies the DEB SHA-512, builds a native pacman package and integrates with the app's standard Update button.

Requires Python **3.12 or newer** (tested on Python 3.14.10), PyYAML (`python-yaml`) and the system packages listed above.

Install the dependencies listed above, close Yandex Music (including the tray), then run `python adapter.py install` as a regular user. Subsequent in-app updates require a running PolicyKit authentication agent and administrator confirmation. The UI can pause while packaging. No vendor binaries are distributed here. The original implementation was tested on CachyOS with 5.132.0 → 5.133.2. The public implementation has a verified local package build; a clean-system install and future releases remain untested.
