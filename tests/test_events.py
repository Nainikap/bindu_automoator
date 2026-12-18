from bindu.events import EventType, bus, emit


def test_emit_puts_event_on_bus():
    while not bus.empty():
        bus.get_nowait()
    event = emit(EventType.TRANSCRIPT, text="next page")
    assert bus.get_nowait() is event
    assert event.type == "transcript"
    assert event.data == {"text": "next page"}
