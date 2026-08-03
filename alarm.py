#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
alarm.py — одноразовый будильник для Termux (Android).

Запуск:
    python alarm.py

Ожидаемый файл:
    mozart.mp3 в текущей папке или рядом с alarm.py

При первом запуске скрипт сам попытается установить mpv через pkg/apt.
"""

import os
import sys
import shutil
import signal
import subprocess
import threading
import time
import datetime
from pathlib import Path

MEDIA_FILE = "mozart.mp3"
DEFAULT_DURATION = 60


def is_termux() -> bool:
    prefix = os.environ.get("PREFIX", "")
    if "com.termux" in prefix:
        return True
    return os.path.isdir("/data/data/com.termux/files/usr")


def ensure_dependencies() -> None:
    if shutil.which("mpv") is not None:
        return

    print("Первый запуск: устанавливаю зависимость mpv ...")

    if not is_termux():
        sys.exit("mpv не найден. Установите его вручную: pkg install -y mpv")

    env = os.environ.copy()
    env["DEBIAN_FRONTEND"] = "noninteractive"

    pkg = shutil.which("pkg") or shutil.which("apt")
    if pkg is None:
        sys.exit("Не найден pkg/apt. Установите mpv вручную: pkg install -y mpv")

    # Обновление может завершиться ошибкой, но установка часто всё равно проходит.
    subprocess.call([pkg, "update", "-y"], env=env, stdin=subprocess.DEVNULL)
    rc = subprocess.call([pkg, "install", "-y", "mpv"], env=env, stdin=subprocess.DEVNULL)

    if rc != 0:
        apt = shutil.which("apt")
        if apt is not None and os.path.basename(pkg) != "apt":
            subprocess.call([apt, "update", "-y"], env=env, stdin=subprocess.DEVNULL)
            rc = subprocess.call([apt, "install", "-y", "mpv"], env=env, stdin=subprocess.DEVNULL)

    if rc != 0 or shutil.which("mpv") is None:
        sys.exit(
            "Не удалось автоматически установить mpv.\n"
            "Проверьте интернет и выполните вручную: pkg update && pkg install -y mpv"
        )


def find_media_file() -> Path:
    search_dirs = [Path.cwd(), Path(__file__).resolve().parent]
    seen_dirs = set()
    target_lower = MEDIA_FILE.lower()

    for directory in search_dirs:
        try:
            resolved_dir = directory.resolve()
        except OSError:
            continue

        if resolved_dir in seen_dirs:
            continue
        seen_dirs.add(resolved_dir)

        exact = resolved_dir / MEDIA_FILE
        if exact.is_file():
            return exact

        try:
            for entry in resolved_dir.iterdir():
                if entry.is_file() and entry.name.lower() == target_lower:
                    return entry
        except OSError:
            pass

    sys.exit(
        f"Файл {MEDIA_FILE} не найден.\n"
        "Положите его в текущую папку или рядом с alarm.py и запустите снова."
    )


def read_alarm_time() -> datetime.time:
    while True:
        raw = input("Введите время будильника (HH:MM или HH:MM:SS): ").strip()
        parts = raw.split(":")
        if len(parts) not in (2, 3):
            print("Неверный формат. Пример: 07:30 или 07:30:00")
            continue

        try:
            hour = int(parts[0])
            minute = int(parts[1])
            second = int(parts[2]) if len(parts) == 3 else 0
            return datetime.time(hour=hour, minute=minute, second=second)
        except (ValueError, TypeError):
            print("Неверное время. Часы 0-23, минуты 0-59, секунды 0-59.")


def read_duration() -> int:
    while True:
        raw = input(
            f"Сколько секунд играть {MEDIA_FILE} (Enter = {DEFAULT_DURATION}): "
        ).strip()

        if not raw:
            return DEFAULT_DURATION

        try:
            seconds = int(raw)
            if seconds > 0:
                return seconds
        except ValueError:
            pass

        print("Введите целое число больше 0.")


def next_alarm_datetime(alarm_time: datetime.time) -> datetime.datetime:
    now = datetime.datetime.now().replace(microsecond=0)
    alarm = datetime.datetime.combine(now.date(), alarm_time)

    if alarm < now:
        alarm += datetime.timedelta(days=1)
        print("Это время уже прошло сегодня, будильник сработает завтра.")

    return alarm


def format_seconds(total: float) -> str:
    total = max(0, int(total))
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def wait_until(target: datetime.datetime) -> None:
    last_printed_second = -1

    while True:
        remaining = (target - datetime.datetime.now()).total_seconds()
        if remaining <= 0:
            break

        current_second = int(remaining)
        if current_second != last_printed_second:
            sys.stdout.write(
                f"\rОжидание до будильника: {format_seconds(remaining)}   "
            )
            sys.stdout.flush()
            last_printed_second = current_second

        time.sleep(0.2 if remaining < 5 else 1.0)

    sys.stdout.write("\r" + " " * 60 + "\r")
    sys.stdout.flush()


def run_termux_utility(executable: str) -> None:
    try:
        proc = subprocess.Popen(
            [executable],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
    except Exception:
        pass


def termux_wake_lock() -> None:
    wake_lock = shutil.which("termux-wake-lock")
    if wake_lock is None:
        return
    run_termux_utility(wake_lock)


def termux_wake_unlock() -> None:
    wake_unlock = shutil.which("termux-wake-unlock")
    if wake_unlock is None:
        return
    run_termux_utility(wake_unlock)


def hms_from_seconds(seconds: int) -> str:
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def flush_stdin() -> None:
    try:
        import termios
        termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    except Exception:
        pass


def stop_process(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return

    try:
        if hasattr(os, "killpg") and hasattr(os, "getpgid"):
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except Exception:
                proc.terminate()
        else:
            proc.terminate()

        proc.wait(timeout=3)
        return
    except Exception:
        pass

    try:
        if hasattr(os, "killpg") and hasattr(os, "getpgid"):
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                proc.kill()
        else:
            proc.kill()

        proc.wait(timeout=2)
    except Exception:
        pass


def play_alarm(media_path: Path, duration: int) -> None:
    print()
    print("=== БУДИЛЬНИК ===")
    print(f"Играет: {media_path.name}")
    print("Нажмите Enter, чтобы выключить раньше.")
    sys.stdout.write("\a")
    sys.stdout.flush()

    stop_event = threading.Event()

    cmd = [
        "mpv",
        "--no-video",
        "--really-quiet",
        "--volume=100",
        "--loop-file=inf",
        f"--length={hms_from_seconds(duration)}",
        str(media_path),
    ]

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        sys.exit(f"Не удалось запустить mpv: {exc}")

    def wait_for_enter() -> None:
        try:
            sys.stdin.readline()
        except Exception:
            pass
        stop_event.set()

    if sys.stdin.isatty():
        flush_stdin()
        listener = threading.Thread(target=wait_for_enter, daemon=True)
        listener.start()

    start = time.monotonic()
    deadline = start + duration

    try:
        while not stop_event.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break

            if proc.poll() is not None:
                elapsed = time.monotonic() - start
                if elapsed < 2.0 and proc.returncode not in (0, -15, 143):
                    print(
                        f"\nОшибка: mpv завершился слишком рано "
                        f"(код {proc.returncode})."
                    )
                    print("Проверьте mozart.mp3 и установку mpv.")
                break

            stop_event.wait(0.2)
    finally:
        stop_process(proc)

    print("Будильник выключен.")


def main() -> None:
    try:
        print("Одноразовый будильник для Termux.")
        print(f"Ожидается файл: {MEDIA_FILE}")

        ensure_dependencies()
        media_path = find_media_file()

        alarm_time = read_alarm_time()
        duration = read_duration()
        target = next_alarm_datetime(alarm_time)

        print(
            f"Будильник установлен на {target.strftime('%Y-%m-%d %H:%M:%S')}. "
            f"Длительность звука: {duration} сек."
        )
        print("Не закрывайте Termux до срабатывания будильника.")

        termux_wake_lock()
        try:
            wait_until(target)
            play_alarm(media_path, duration)
        finally:
            termux_wake_unlock()

        print("Готово. Для следующего будильника запустите: python alarm.py")

    except KeyboardInterrupt:
        print("\nБудильник отменён пользователем.")
    except EOFError:
        print("\nВвод прерван. Будильник не установлен.")
        sys.exit(1)


if __name__ == "__main__":
    main()