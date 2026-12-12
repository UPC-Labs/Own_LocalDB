class FakeProvider:
    def __init__(self, *replies):
        self.replies = list(replies)

    def complete(self, system, messages, max_tokens=1500):
        return self.replies.pop(0)
