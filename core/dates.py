import calendar
from datetime import date


def add_months(d, months):
    year, month_index = divmod(d.year * 12 + d.month - 1 + months, 12)
    month = month_index + 1
    last_day = calendar.monthrange(year, month)[1]
    if d.day == calendar.monthrange(d.year, d.month)[1]:
        return date(year, month, last_day)
    return date(year, month, min(d.day, last_day))


def month_end(year, month):
    return date(year, month, calendar.monthrange(year, month)[1])


def fiscal_quarter(end, fy_end_month):
    return ((end.month - fy_end_month - 1) % 12) // 3 + 1
