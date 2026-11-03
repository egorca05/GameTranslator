# Внешние компоненты

Лицензия `LICENSE` относится к исходному коду этого проекта. Внешние библиотеки
и модели сохраняют собственные лицензии и уведомления; они устанавливаются
отдельно и не входят в исходный ZIP.

| Компонент | Официальный источник |
|---|---|
| Python | https://www.python.org/ |
| Qt for Python / PySide6 Essentials | https://doc.qt.io/qtforpython-6/ |
| RapidOCR и модели OCR | https://github.com/RapidAI/RapidOCR |
| ONNX Runtime | https://github.com/microsoft/onnxruntime |
| CTranslate2 | https://github.com/OpenNMT/CTranslate2 |
| SentencePiece | https://github.com/google/sentencepiece |
| DXcam | https://github.com/ra1nty/DXcam |
| NumPy | https://numpy.org/ |
| OpenCV | https://opencv.org/ |
| Argos Translate и каталог языковых пакетов | https://github.com/argosopentech/argos-translate |
| Модель en_ru 1.9 | https://data.argosopentech.com/argospm/v1/translate-en_ru-1_9.argosmodel |

Программа использует предобученную модель автора Aleksey Kutashov, распространяемую
как пакет Argos `translate-en_ru-1_9`. Оригинальные `README.md` и `metadata.json`
сохраняются рядом с установленной моделью. Её README содержит атрибуции обучающих
корпусов OPUS, OpenSubtitles, Tatoeba, TED и других источников. Дополнительная
информация автора: https://community.libretranslate.com/t/new-argos-model-en-ru-and-ru-en/872/

RapidOCR: условия моделей и атрибуции указаны в официальной документации:
https://rapidai.github.io/RapidOCRDocs/main/en/models/overview/

Argos-библиотека с зависимостями Stanza/PyTorch здесь не используется:
SentencePiece и CTranslate2 запускают её модель напрямую. Наличие бесплатного
доступа к пакету не заменяет условия лицензий его компонентов при дальнейшей
публикации или распространении продукта.


Версия 0.5 дополнительно использует Windows Capture 2.0.1 (MIT),
https://github.com/NiiightmareXD/windows-capture/tree/main/windows-capture-python
для захвата конкретного HWND через Windows Graphics Capture.
Нативный Windows x64 wheel устанавливается отдельно командой --no-deps:
нужные ему numpy и cv2 уже предоставлены основными зависимостями проекта.
Это предотвращает параллельную установку конфликтующих дистрибутивов
opencv-python и opencv-python-headless.
