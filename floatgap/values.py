import json
import re
from fractions import Fraction


class Reject(ValueError):
    pass


def require(condition, code):
    if not condition:
        raise Reject(code)


def fields(value, *names):
    require(type(value) is dict and value.keys() == set(names), 'INVALID_FIELDS')
    return value


def integer(value, low=0, high=4096):
    require(type(value) is int and low <= value <= high, 'INVALID_INTEGER')
    return value


def exact(value, low, high):
    if type(value) is int:
        result = Fraction(integer(value, -4096, 4096))
    else:
        require(type(value) is str and re.fullmatch(r'-?0*[0-9]{1,4}/0*[0-9]{1,3}', value), 'INVALID_QUANTITY')
        numerator, denominator = value.split('/')
        n = int(numerator.lstrip('-').lstrip('0') or '0')
        n = -n if numerator.startswith('-') else n
        d = int(denominator.lstrip('0') or '0')
        require(abs(n) <= 4096 and 0 < d <= 256, 'INVALID_QUANTITY')
        result = Fraction(n, d)
    require(low <= result <= high, 'QUANTITY_RANGE')
    return result


def ident(value):
    require(type(value) is str and re.fullmatch(r'[A-Za-z0-9_-]{1,64}', value), 'INVALID_ID')
    return value


def clamp(x, low, high):
    return min(high, max(low, x))


def sign(x):
    return (x > 0) - (x < 0)


def encode(value):
    def fraction(x):
        if not isinstance(x, Fraction):
            raise TypeError(type(x))
        return x.numerator if x.denominator == 1 else str(x)
    return json.dumps(value, default=fraction, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def decode(text):
    def pairs(items):
        result = dict(items)
        require(len(result) == len(items), 'DUPLICATE_KEY')
        return result

    def invalid(_):
        raise Reject('INVALID_NUMBER')
    return json.loads(text, object_pairs_hook=pairs, parse_float=invalid, parse_constant=invalid)


UNITS = ('A', 'B')
