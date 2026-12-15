"""Validate stable block identities without passing board text to the conversation."""
from .board_fingerprint import board_fingerprint


class BoardBlocks:
    def __init__(self, documents, states, current, current_state):
        self.documents = documents
        self.current = current
        self.states = states
        self.current_state = current_state
        self.by_id = None

    def lookup(self, block_id):
        if self.by_id is None:
            self.by_id = {}
            stack = [self.documents[self.current]["content_json"]]
            while stack:
                node = stack.pop()
                if not isinstance(node, dict):
                    continue
                key = (node.get("attrs") or {}).get("blockId")
                if isinstance(key, str) and key:
                    self.by_id[key] = None if key in self.by_id else node
                stack.extend(node.get("content", []))
        return self.by_id.get(block_id)

    def targets(self, node):
        location = node.decision_metadata.get("board_reply_location")
        original = self.documents.get(node.document_ref)
        if not isinstance(location, dict) or location.get("version") != 1 or not original:
            return []
        if location.get("lesson_id") != node.lesson_id or location.get("document_id") != original["id"]:
            return []
        result = []
        targets = location.get("targets")
        if not isinstance(targets, list) or len(targets) > 256:
            return []
        for target in targets[:8]:
            if not isinstance(target, dict):
                continue
            key, path = target.get("block_id"), target.get("path")
            if not isinstance(key, str) or not isinstance(path, list) or not 0 < len(path) <= 32:
                continue
            saved = original["content_json"]
            for index in path:
                children = saved.get("content", [])
                if type(index) is not int or not 0 <= index < len(children):
                    saved = None
                    break
                saved = children[index]
            if not saved or (saved.get("attrs") or {}).get("blockId", "") != key:
                continue
            fingerprint = target.get("node_hash")
            if board_fingerprint(saved) != fingerprint:
                continue
            if target.get("kind", "node") == "text":
                start, end = target.get("start"), target.get("end")
                length = sum(len(c.get("text", "")) if c.get("type") == "text" else 1
                             for c in saved.get("content", []) if isinstance(c, dict))
                if type(start) is not int or type(end) is not int or not 0 <= start < end <= length:
                    continue
            if self.current == node.document_ref:
                status = "unchanged"
            else:
                live = self.lookup(key) if key else None
                status = ("unavailable" if live is None else
                          "unchanged" if board_fingerprint(live) == fingerprint else "changed")
            original_state = self.states.get(node.input_state_ref)
            if status == "unchanged" and key and original_state and self.current_state:
                before = original_state.versions.get(key)
                now = self.current_state.versions.get(key)
                if before and now and before != now:
                    status = "version_changed"
            result.append({"block_id": key, "version": fingerprint, "status": status})
        return result
