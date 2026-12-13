import json

from som_agentic_player.cli.ControlProtocol import UNKNOWN_COMMAND, WK_USAGE, accepted_command


class WorldKnowledgeControl:
    """Page through the stored KM snapshot without querying or evaluating KM."""

    PAGE_SIZE = 20
    TEXT_SIZE = 4000
    PREVIEW_SIZE = 160

    def __init__(self, knowledge):
        self.situation = knowledge.situation if knowledge is not None else None

    def handle(self, argument: str) -> str:
        command = accepted_command("wk " + argument)
        if command is None:
            return UNKNOWN_COMMAND
        parts = command.split()[1:]
        if not parts or parts[0] == "help":
            result = self._summary()
        elif self.situation is None:
            result = self._summary()
        else:
            try:
                result = self._navigate(parts)
            except (LookupError, ValueError) as exc:
                result = {"error": str(exc), "usage": WK_USAGE}
        return json.dumps(result, indent=2, ensure_ascii=True)

    def _summary(self):
        situation = self.situation
        return {"status": "loaded" if situation is not None else "unavailable", "source": "stored_km_situation", "player": self._label(situation.player_name) if situation is not None else None, "frames": len(situation.frames) if situation is not None else 0, "assertions": sum(len(frame.assertions) for frame in situation.frames) if situation is not None else 0, "usage": WK_USAGE, "next": "wk frames" if situation is not None else None, "note": "Browsing the stored snapshot. Frame, assertion, and value indices start at zero." if situation is not None else "No KM situation has been loaded. Log on as the configured agent character; attached host sessions load on play or bootstrap."}

    def _navigate(self, parts):
        action, *args = parts
        if action == "frames":
            offset = int(args[0]) if args else 0
            frames = self.situation.frames
            items = [{"index": index, "reference": self._label(frame.reference), "assertions": len(frame.assertions), "open": f"wk frame {index}"} for index, frame in enumerate(frames[offset:offset + self.PAGE_SIZE], offset)]
            return self._page(items, len(frames), offset, "wk frames")
        if action == "root":
            index, frame = self._frame("*" + self.situation.player_name)
            return self._show_frame(index, frame, 0)
        index, frame = self._frame(args[0])
        if action == "frame":
            return self._show_frame(index, frame, int(args[1]) if len(args) > 1 else 0)
        assertion_index = int(args[1])
        if assertion_index >= len(frame.assertions):
            raise LookupError("Assertion index is out of range. Use wk frame to list assertions.")
        assertion = frame.assertions[assertion_index]
        header = {"frame_index": index, "frame": self._label(frame.reference), "assertion_index": assertion_index, "slot": self._label(assertion.slot), "facet": assertion.facet}
        if action == "values":
            offset = int(args[2]) if len(args) > 2 else 0
            items = [self._preview(value, str(position), index, assertion_index) for position, value in enumerate(assertion.values[offset:offset + self.PAGE_SIZE], offset)]
            return {**header, **self._page(items, len(assertion.values), offset, f"wk values {index} {assertion_index}")}
        path = args[2]
        value = self._value(assertion, path)
        if action == "follow":
            if value.kind != "reference":
                raise ValueError("Only a frame reference can be followed.")
            target_index, target = self._frame(value.value)
            return self._show_frame(target_index, target, 0)
        offset = int(args[3]) if len(args) > 3 else 0
        prefix = f"wk value {index} {assertion_index} {path}"
        header.update({"path": path, "kind": value.kind, "back": f"wk values {index} {assertion_index}" if "." not in path else f"wk value {index} {assertion_index} {path.rsplit('.', 1)[0]}"})
        if value.kind == "list":
            items = [self._preview(item, f"{path}.{position}", index, assertion_index) for position, item in enumerate(value.items[offset:offset + self.PAGE_SIZE], offset)]
            return {**header, **self._page(items, len(value.items), offset, prefix)}
        if isinstance(value.value, str):
            chunk = value.value[offset:offset + self.TEXT_SIZE]
            next_offset = offset + len(chunk) if offset + len(chunk) < len(value.value) else None
            result = {**header, "value": chunk, "length": len(value.value), "offset": offset, "next_offset": next_offset, "next": f"{prefix} {next_offset}" if next_offset is not None else None}
            if value.kind == "reference":
                result["follow"] = f"wk follow {index} {assertion_index} {path}"
            return result
        return {**header, "value": value.value}

    def _frame(self, selector):
        frames = self.situation.frames
        if selector.isascii() and selector.isdecimal():
            if len(selector) > 9 or int(selector) >= len(frames):
                raise LookupError("Frame index is out of range. Use wk frames to list frames.")
            index = int(selector)
            return index, frames[index]
        for index, frame in enumerate(frames):
            if frame.reference == selector:
                return index, frame
        raise LookupError("Frame is not stored in this KM snapshot. Use wk frames to list frames.")

    def _show_frame(self, index, frame, offset):
        items = [{"index": position, "slot": self._label(assertion.slot), "facet": assertion.facet, "values": len(assertion.values), "open": f"wk values {index} {position}"} for position, assertion in enumerate(frame.assertions[offset:offset + self.PAGE_SIZE], offset)]
        return {"frame_index": index, "reference": self._label(frame.reference), "back": "wk frames", **self._page(items, len(frame.assertions), offset, f"wk frame {index}")}

    def _value(self, assertion, path):
        values = assertion.values
        for token in path.split("."):
            position = int(token)
            if position >= len(values):
                raise LookupError("Value path is out of range.")
            value = values[position]
            values = value.items if value.kind == "list" else ()
        return value

    def _preview(self, value, path, frame_index, assertion_index):
        result = {"path": path, "kind": value.kind, "open": f"wk value {frame_index} {assertion_index} {path}"}
        if value.kind == "list":
            result["items"] = len(value.items)
        else:
            result["preview"] = self._label(value.value) if isinstance(value.value, str) else value.value
        if value.kind == "reference":
            result["follow"] = f"wk follow {frame_index} {assertion_index} {path}"
        return result

    def _page(self, items, total, offset, prefix):
        next_offset = offset + len(items) if offset + len(items) < total else None
        return {"total": total, "offset": offset, "next_offset": next_offset, "next": f"{prefix} {next_offset}" if next_offset is not None else None, "items": items}

    def _label(self, text):
        return text[:self.PREVIEW_SIZE] + ("..." if len(text) > self.PREVIEW_SIZE else "")
