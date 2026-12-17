import re

_CODE = re.compile(r"^[A-Z]{3}$")


class Currency:
    def __init__(self, code: str) -> None:
        self.code = code

    @classmethod
    def __get_validators__(cls):
        yield cls.validate

    @classmethod
    def validate(cls, value):
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise TypeError("currency must be a string")
        code = value.strip().upper()
        if not _CODE.fullmatch(code):
            raise ValueError("currency must be a three-letter code")
        return cls(code)

    def __eq__(self, other):
        if isinstance(other, Currency):
            return self.code == other.code
        return NotImplemented

    def __str__(self) -> str:
        return self.code
