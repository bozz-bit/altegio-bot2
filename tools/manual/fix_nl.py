import sys

root = sys.argv[1]
NL = "\\n"  # literal backslash-n as it must appear in the source

def fix(path, pairs):
    p = root + "/" + path
    s = open(p, encoding="utf-8").read()
    for old, new in pairs:
        assert old in s, (path, old)
        s = s.replace(old, new)
    open(p, "w", encoding="utf-8", newline="").write(s)

fix("check_ai.py", [
    ('print(f"\nClaude {', 'print(f"' + NL + 'Claude {'),
    ('print("\nЗапасной шлюз', 'print("' + NL + 'Запасной шлюз'),
    ('print("\nИтог:", "всё работает." if claude_ok', 'print("' + NL + 'Итог:", "всё работает." if claude_ok'),
])
fix("report_parser.py", [
    ('result[-1]["content"] += "\n\n" + item["content"]\n        else:\n            result.append({"role": item["role"], "content": item["content"]})\n    return result\n\n\nasync def parse_claude',
     'result[-1]["content"] += "' + NL + NL + '" + item["content"]\n        else:\n            result.append({"role": item["role"], "content": item["content"]})\n    return result\n\n\nasync def parse_claude'),
])
print("fixed")
