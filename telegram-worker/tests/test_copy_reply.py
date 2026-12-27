import asyncio, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from copy_reply import is_copy_command, parse_post_link, build_metadata, copy_message, resolve_chat_entity, parse_copy_link_command, delete_command_message

def test_command():
    assert is_copy_command("کپی")
    assert is_copy_command(" كپي ")
    assert not is_copy_command("کپی کن")
    assert not is_copy_command("")

def test_links():
    assert parse_post_link("https://t.me/FarvahrBotGuide/15")["message_id"] == 15
    assert parse_post_link("t.me/FarvahrBotGuide/15")["chat"] == "FarvahrBotGuide"
    internal = parse_post_link("https://t.me/c/1234567890/42")
    assert internal["chat"] == -1001234567890 and internal["message_id"] == 42
    assert parse_post_link("https://t.me/c/123/7/42")["message_id"] == 42
    assert parse_post_link("https://t.me/joinchat/abc") is None
    assert parse_post_link("سلام") is None

def test_metadata():
    class S: username="ali"; id=1
    class C: title="گروه تست"
    text = build_metadata(chat=C(), sender=S())
    assert "@ali" in text and "گروه تست" in text

class FakeMsg:
    id=5; message="سلام دنیا"; entities=None; media=None; photo=None
    voice=None; video_note=None; video=None; sticker=None; gif=None
    audio=None; document=None; poll=None; contact=None; geo=None
    venue=None; action=None; grouped_id=None; date=None
    async def get_sender(self):
        class S: username="ali"; id=1
        return S()

class FakeClient:
    def __init__(self): self.sent=[]
    async def send_message(self, entity, text, **kw):
        self.sent.append((entity, text, kw))
        class M: id=99
        return M()

def test_copy_text():
    client=FakeClient()
    class C: title="گروه"
    sent=asyncio.run(copy_message(client, C(), FakeMsg(), chat=C()))
    assert sent==99
    assert client.sent[0][1]=="سلام دنیا"
    assert "کپی ذخیره شد" in client.sent[1][1]

class UncachedClient:
    """Simulates live failure: get_entity(marked group id) ValueError."""
    async def get_entity(self, chat_id):
        raise ValueError("Could not find the input entity")
    async def iter_dialogs(self, limit=300):
        class D: pass
        d=D(); d.id=-1001234567890
        class E: title="گروه واقعی"
        d.entity=E()
        yield d

def test_resolve_uncached_group():
    entity=asyncio.run(resolve_chat_entity(UncachedClient(), -1001234567890))
    assert entity.title=="گروه واقعی"

def test_direct_link():
    assert parse_copy_link_command("کپی https://t.me/FarvahrBotGuide/15")=="https://t.me/FarvahrBotGuide/15"
    assert parse_copy_link_command("كپي t.me/c/1234567890/42")=="https://t.me/c/1234567890/42"
    assert parse_copy_link_command("کپی سلام") is None
    assert parse_copy_link_command("کپی") is None

if __name__=="__main__":
    print("copy_reply tests passed")


def test_private_delete_revoke():
    class Peer: pass
    peer=Peer()
    class Client:
        def __init__(self): self.calls=[]
        async def get_input_entity(self, chat_id): return peer
        async def delete_messages(self, entity, ids, revoke=False):
            self.calls.append((entity, ids, revoke))
            if entity is not peer: raise ValueError("bad peer")
    class Msg: peer_id=None
    class Event:
        message=Msg(); chat=None
        async def get_input_chat(self): raise ValueError("no cache")
        async def get_chat(self): return None
    client=Client()
    assert asyncio.run(delete_command_message(client, Event(), 123, 45))
    assert client.calls[-1]==(peer,[45],True)
    assert all(c[2] is True for c in client.calls)

if __name__=="__main__":
    test_command(); test_links(); test_metadata(); test_copy_text(); test_resolve_uncached_group(); test_direct_link(); test_private_delete_revoke()
    print("copy_reply tests passed")

def test_premium_and_rich_fallback():
    from copy_reply import plain_entities, rich_plain_text
    class MessageEntityCustomEmoji: document_id=123
    class Bold: document_id=None
    assert len(plain_entities([MessageEntityCustomEmoji(), Bold()]))==1
    class TextPlain:
        def __init__(self,text): self.text=text
    class TextCustomEmoji:
        alt="🔥"
    class TextConcat:
        def __init__(self,texts): self.texts=texts
    class PageBlockParagraph:
        def __init__(self,text): self.text=text
    class PageBlockDivider: pass
    class Rich:
        blocks=[PageBlockParagraph(TextConcat([TextPlain("سلام "),TextCustomEmoji()])),
                PageBlockDivider(),
                PageBlockParagraph(TextPlain("دنیا"))]
    assert rich_plain_text(Rich())=="سلام 🔥\n———\nدنیا"
    # Rich message with empty classic text must copy via fallback.
    class RichMsg(FakeMsg):
        message=""; rich_message=Rich()
    client=FakeClient()
    class C: title="کانال قفل"
    sent=asyncio.run(copy_message(client,C(),RichMsg(),chat=C()))
    assert sent==99
    assert "سلام 🔥" in client.sent[0][1]

test_premium_and_rich_fallback()
print('rich premium tests passed')
