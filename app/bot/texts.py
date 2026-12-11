"""Тексты сообщений."""


def form_summary(info: dict) -> str:
    lines = [
        f"📝 {info['title']}  {info['subject']}",
        f"Аудитория: {info['room'] or 'не задана'}",
        "Преподаватели: " + ", ".join(info["teachers"]),
        f"Учеников: {len(info['rows'])}",
        "",
    ]
    for student in info["rows"]:
        if student["writeoff"]:
            lines.append(f"• {student['name']} — списание: {student['writeoff']}")
        else:
            lines.append(f"• {student['name']} — без списания {student['status']}".rstrip())
    return "\n".join(lines)

def format_report_block(entry: dict) -> str:
    return "\n".join([
        f"Педагог: {entry['teacher']}",
        f"Локация: {entry['location']}",
        f"Группа: {entry['group']}",
        f"Модуль: {entry['module']}",
        f"Количество детей всего / количество пришедших: {entry['attendance']}",
        f"Хорошие новости /победы: {entry['good_news']}",
        f"Комментарии: {entry['comment']}",
    ])


def format_report(entries: list[dict]) -> str:
    return "\n\n".join(format_report_block(entry) for entry in entries)
