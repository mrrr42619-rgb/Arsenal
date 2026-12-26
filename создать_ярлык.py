# -*- coding: utf-8 -*-
"""
создать_ярлык.py - делает ярлык "Арсенал" на рабочем столе и в меню Пуск.

Запускается автоматически из УСТАНОВКА.bat, но можно и вручную:
    python создать_ярлык.py            - создать ярлыки
    python создать_ярлык.py --autostart - плюс автозапуск при включении ПК
    python создать_ярлык.py --remove    - убрать автозапуск
    python создать_ярлык.py --no-refresh - без обновления кэша иконок
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "Арсенал"


def _python_exe(windowed=True):
    """
    Путь к интерпретатору. pythonw.exe запускает программу БЕЗ чёрного
    окна консоли - нам нужно именно это, окно рисует сам Арсенал.
    """
    candidates = []
    for folder in (os.path.join(HERE, ".venv", "Scripts"),
                   os.path.join(HERE, "venv", "Scripts")):
        candidates.append(os.path.join(folder, "pythonw.exe" if windowed
                                       else "python.exe"))
    current = sys.executable or ""
    if windowed and current.lower().endswith("python.exe"):
        candidates.append(current[:-len("python.exe")] + "pythonw.exe")
    candidates.append(current)
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return current


def _desktop():
    """Путь к рабочему столу (учитывает OneDrive и русские папки)."""
    if os.name == "nt":
        try:
            import ctypes.wintypes
            buffer = ctypes.create_unicode_buffer(1024)
            # CSIDL_DESKTOPDIRECTORY = 0x10
            ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buffer)
            if buffer.value and os.path.isdir(buffer.value):
                return buffer.value
        except Exception:
            pass
    for name in ("Desktop", "Рабочий стол"):
        path = os.path.join(os.path.expanduser("~"), name)
        if os.path.isdir(path):
            return path
    return os.path.expanduser("~")


def _icon():
    """
    Какой файл иконки ставить ярлыку.

    Windows показывает .ico; PNG оставляем запасным - если .ico почему-то
    нет, ярлык не останется с белым листом бумаги.
    """
    for имя in ("arsenal.ico", "arsenal_icon.png"):
        путь = os.path.join(HERE, имя)
        if os.path.isfile(путь):
            return путь
    return ""


def refresh_icons():
    """
    Обновляет кэш иконок Windows.

    Без этого проводник и панель задач могут показывать старую иконку или
    белый лист бумаги: Windows кэширует значки и не замечает, что файл
    icon поменялся. Чистим кэш и просим проводник перечитать значки.
    """
    if os.name != "nt":
        print("Обновление кэша иконок: только для Windows.")
        return False
    import subprocess
    выполнено = False
    try:
        subprocess.run(["ie4uinit.exe", "-show"], capture_output=True, timeout=30)
        выполнено = True
    except Exception:
        pass
    try:
        subprocess.run(["ie4uinit.exe", "-ClearIconCache"], capture_output=True,
                       timeout=30)
        выполнено = True
    except Exception:
        pass
    try:
        # Перезапуск проводника без закрытия окон программ: explorer сам
        # поднимется обратно.
        subprocess.run(["taskkill", "/f", "/im", "explorer.exe"],
                       capture_output=True, timeout=30)
        subprocess.Popen(["explorer.exe"])
        выполнено = True
    except Exception:
        pass
    print("Кэш иконок обновлён." if выполнено
          else "Обновить кэш иконок не удалось - перезагрузите компьютер.")
    return выполнено


def _startup_folder():
    return os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                        "Start Menu", "Programs", "Startup")


def _start_menu():
    return os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                        "Start Menu", "Programs")


def make_shortcut(folder, name=NAME, minimized=False):
    """Создаёт .lnk. Возвращает путь или None."""
    if os.name != "nt" or not folder or not os.path.isdir(folder):
        return None
    target = os.path.join(folder, f"{name}.lnk")
    script = os.path.join(HERE, "main.py")
    icon = _icon()
    python = _python_exe(windowed=True)

    # 1) через pywin32
    try:
        import pythoncom
        from win32com.shell import shell

        link = pythoncom.CoCreateInstance(
            shell.CLSID_ShellLink, None,
            pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
        link.SetPath(python)
        link.SetArguments(f'"{script}"')
        link.SetWorkingDirectory(HERE)
        link.SetDescription("Голосовой ассистент Арсенал")
        if icon:
            link.SetIconLocation(icon, 0)
        if minimized:
            link.SetShowCmd(7)          # свернуть в панель задач
        link.QueryInterface(pythoncom.IID_IPersistFile).Save(target, 0)
        return target
    except Exception:
        pass

    # 2) запасной путь - через PowerShell, без сторонних библиотек
    try:
        import subprocess
        icon_line = f'$s.IconLocation = "{icon}";' if icon else ""
        script_ps = (
            f'$w = New-Object -ComObject WScript.Shell;'
            f'$s = $w.CreateShortcut("{target}");'
            f'$s.TargetPath = "{python}";'
            f'$s.Arguments = \'"{script}"\';'
            f'$s.WorkingDirectory = "{HERE}";'
            f'$s.Description = "Голосовой ассистент Арсенал";'
            f'{icon_line}'
            f'$s.Save()'
        )
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive",
                        "-Command", script_ps],
                       capture_output=True, timeout=60)
        if os.path.isfile(target):
            return target
    except Exception:
        pass
    return None


def enable_autostart():
    path = make_shortcut(_startup_folder(), NAME, minimized=True)
    if path:
        print(f"  Автозапуск включён: {path}")
        return True
    print("  Не удалось включить автозапуск.")
    return False


def disable_autostart():
    path = os.path.join(_startup_folder(), f"{NAME}.lnk")
    if os.path.isfile(path):
        try:
            os.remove(path)
            print("  Автозапуск выключен.")
            return True
        except Exception as exc:
            print(f"  Не удалось убрать автозапуск: {exc}")
            return False
    print("  Автозапуск и так выключен.")
    return True


def main():
    if os.name != "nt":
        print("Ярлыки создаются только на Windows.")
        return

    args = [a.lower() for a in sys.argv[1:]]

    if "--remove" in args:
        disable_autostart()
        return

    created = []
    path = make_shortcut(_desktop())
    if path:
        created.append("рабочий стол")
    path = make_shortcut(_start_menu())
    if path:
        created.append("меню Пуск")

    if created:
        print(f"  Ярлык «{NAME}» создан: {', '.join(created)}.")
        # Иконка поменялась - просим Windows перечитать значки, иначе
        # проводник и панель задач держат в кэше старое изображение
        # (частая причина «белого листа бумаги» вместо иконки).
        if "--no-refresh" not in args:
            refresh_icons()
    else:
        print("  Не удалось создать ярлык.")
        print("  Запускайте программу файлом Арсенал.bat")

    if "--autostart" in args:
        enable_autostart()


if __name__ == "__main__":
    main()
