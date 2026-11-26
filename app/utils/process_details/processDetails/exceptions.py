# Python
from typing import List


class ReferencesNotFoundError(Exception):
    def __init__(self, refs: List[str], type_format: str) -> None:
        self.refs: List[str] = refs
        self.type_format: str = type_format
        self.message: str = (
            'Referencias no encontradas en el consolidado de '
            + type_format
            + ': '
            + ', '.join(str(ref) for ref in refs)
        )
        super().__init__(self.message)
