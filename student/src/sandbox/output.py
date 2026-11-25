"""Bounded output preserving the beginning and end of diagnostics."""

OUTPUT_NOTICE = "\n[Output truncated due to size limit]\n"


def truncate_middle(text, limit, notice=OUTPUT_NOTICE):
    """Keep `limit` content characters, adding a truncation marker if needed."""
    if len(text) <= limit:
        return text
    head = (limit + 1) // 2
    tail = limit // 2
    return text[:head] + notice + (text[-tail:] if tail else "")


class HeadTailBuffer:
    """Buffer a stream in bounded memory, even when its middle is already omitted."""

    def __init__(self, limit):
        self.limit = limit
        self.text = ""
        self.truncated = False

    def append(self, text, omitted=False):
        combined = self.text + text
        if len(combined) > self.limit or omitted:
            head = (self.limit + 1) // 2
            tail = self.limit // 2
            self.text = combined[:head] + (combined[-tail:] if tail else "")
            self.truncated = True
        else:
            self.text = combined

    def getvalue(self):
        if not self.truncated:
            return self.text
        head = (self.limit + 1) // 2
        return self.text[:head] + OUTPUT_NOTICE + self.text[head:]
