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


def format_assistant_report_block(entry: dict) -> str:
    absent = entry.get("absent_reasons") or []
    if not absent:
        absent_text = "0"
    else:
        absent_lines = [str(len(absent))]
        for student in absent:
            absent_lines.append(f"- {student['name']} — {student['reason']}")
        absent_text = "\n".join(absent_lines)

    return "\n".join([
        f"Ассистент: {entry['assistant']}",
        f"Локация: {entry['location']}",
        f"Группа: {entry['group']}",
        f"Количество отсутствующих (имена + причина): {absent_text}",
        f"Хорошие новости/достижения: {entry['good_news']}",
        f"Проблемы в группе (у конкретных резидентов или в целом): {entry['problems']}",
    ])


def format_report(entries: list[dict], role: str | None = "tutor") -> str:
    formatter = format_assistant_report_block if role == "assistant" else format_report_block
    return "\n\n".join(formatter(entry) for entry in entries)
