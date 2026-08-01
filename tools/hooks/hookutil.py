"""hookutil.py — общий код сторожей (не хук, библиотека).

Вынесено, чтобы strip_heredocs был один на всех: иначе сторож, судящий по сырой
строке команды, блокирует git push / опасный путь, УПОМЯНУТЫЙ в данных heredoc
(в тексте карточки, в цитате правила), а не выполняемый. Тело heredoc — это данные,
которые команда записывает, а не действие.
"""
import re

HEREDOC_START = re.compile(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?")


def strip_heredocs(command):
    """Убрать ТЕЛО heredoc'ов, оставив саму команду.

    Иначе сторож судит по тексту, который всего лишь ЗАПИСЫВАЕТСЯ: команда
    `cat >> file <<'EOF' … git push … EOF` — это дописывание (`>>`), а опасное
    (`git push`) лежит в данных.

    Если закрывающий маркер не найден — это НЕ heredoc (`<<` в кавычках: битовый
    сдвиг, цитата), хвост НЕ вырезаем: иначе сторож слепнет ко всем строкам после
    такой (напр. `echo "shift << left"` спрятал бы последующую запись).
    """
    lines = command.split("\n")
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        marker = None
        for m in HEREDOC_START.finditer(line):
            marker = m.group(1)          # берём последний на строке
        i += 1
        if marker:
            j = i
            while j < len(lines) and lines[j].strip() != marker:
                j += 1
            if j < len(lines):
                i = j + 1                # настоящий heredoc: тело и маркер вырезаны
    return "\n".join(out)
