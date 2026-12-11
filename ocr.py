# -*- coding: utf-8 -*-
"""Windows 系统自带 OCR（按需加载，离线免费）。"""
import os
import sys

_engine = None
_init_failed = None


def _init():
    """惰性初始化 WinRT OCR 引擎。"""
    global _engine, _init_failed
    if _engine is not None or _init_failed is not None:
        return
    try:
        import asyncio
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.globalization import Language

        langs = OcrEngine.available_recognizer_languages
        preferred = None
        for l in langs:
            tag = l.language_tag.lower()
            if tag.startswith("zh"):
                preferred = l
                break
        if preferred is None and len(langs) > 0:
            preferred = langs[0]
        if preferred is None:
            _init_failed = "系统未安装任何 OCR 识别语言"
            return
        _engine = OcrEngine.try_create_from_language(Language(preferred.language_tag))
        if _engine is None:
            _init_failed = "OCR 引擎创建失败"
    except Exception as e:
        _init_failed = "OCR 初始化失败: %s" % e


def is_available():
    _init()
    return _engine is not None


def last_error():
    return _init_failed


def recognize_file(path):
    """识别图片文件中的文字，返回 (text, error)。"""
    _init()
    if _engine is None:
        return "", _init_failed or "OCR 不可用"
    try:
        import asyncio
        from winrt.windows.storage import StorageFile, FileAccessMode
        from winrt.windows.graphics.imaging import BitmapDecoder

        async def _run():
            file = await StorageFile.get_file_from_path_async(os.path.abspath(path))
            stream = await file.open_async(FileAccessMode.READ)
            decoder = await BitmapDecoder.create_async(stream)
            bitmap = await decoder.get_software_bitmap_async()
            result = await _engine.recognize_async(bitmap)
            return result.text

        return asyncio.run(_run()), None
    except Exception as e:
        return "", "OCR 识别失败: %s" % e


def recognize_image(image):
    """识别 PIL.Image，返回 (text, error)。"""
    tmp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_ocr_tmp.png")
    try:
        image.save(tmp)
        return recognize_file(tmp)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass


def recognize_clipboard_image():
    """从剪贴板读取图片并识别，返回 (text, error)。
    先试 PIL（标准截图 DIB），失败则回退到 Qt 的剪贴板图片。
    """
    try:
        from PIL import ImageGrab
        img = ImageGrab.grabclipboard()
        if img is not None and not isinstance(img, list):
            return recognize_image(img)
        if isinstance(img, list) and img:
            return "", "剪贴板中是文件列表，不是图片"
    except Exception:
        pass
    # 回退：Qt 剪贴板（QImage -> PIL）
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None:
            qimg = app.clipboard().image()
            if not qimg.isNull():
                from PIL import Image
                qimg.save(os.path.join(os.path.dirname(os.path.abspath(__file__)), "_ocr_qt_tmp.png"))
                tmp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_ocr_qt_tmp.png")
                text, err = recognize_file(tmp)
                try:
                    os.remove(tmp)
                except Exception:
                    pass
                return text, err
    except Exception:
        pass
    return "", "剪贴板中没有图片"
