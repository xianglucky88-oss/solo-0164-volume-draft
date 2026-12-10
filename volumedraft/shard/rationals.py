"""精确有理数的输入规范化与 JSON 无损序列化。"""

from fractions import Fraction


def rational(value):
    """把 int、Fraction、浮点（仅限有限值）或 'p/q' 字符串转为 Fraction。"""
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, float):
        return Fraction(value)
    if isinstance(value, str):
        return Fraction(value)
    raise TypeError(f'无法解释为有理数: {value!r}')


def positive_rational(value):
    outcome = rational(value)
    if outcome <= 0:
        raise ValueError('该量必须为正有理数')
    return outcome


def nonneg_rational(value):
    outcome = rational(value)
    if outcome < 0:
        raise ValueError('该量必须为非负有理数')
    return outcome


def rational_vector(values):
    outcome = tuple(rational(value) for value in values)
    if not outcome:
        raise ValueError('特征向量不能为空')
    return outcome


def dump_number(value):
    """Fraction -> 'num/den'，int -> 十进制字符串，保证往返无损。"""
    if not isinstance(value, Fraction):
        value = Fraction(value)
    if value.denominator == 1:
        return str(value.numerator)
    return f'{value.numerator}/{value.denominator}'


def load_number(text):
    return Fraction(text)
