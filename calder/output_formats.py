"""Adapt a structured Chat Completions request without changing local validation."""
import json


def prepare(mode, messages, response_format):
    """Put the object schema in the system prompt when the gateway cannot enforce it."""
    if response_format is None or mode == "schema":
        return messages, response_format
    if mode not in ("json", "prompt"):
        raise ValueError("Choose a supported structured output mode.")

    guidance = "Return exactly one JSON object. Omit Markdown fences and commentary."
    kind = response_format.get("type") if isinstance(response_format, dict) else None
    if kind == "json_schema":
        spec = response_format.get("json_schema")
        schema = spec.get("schema") if isinstance(spec, dict) else None
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise ValueError("Structured output requires a JSON object schema.")
        guidance += " The object must conform to the following JSON Schema. Return the data only.\n"
        guidance += json.dumps(schema, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    elif kind != "json_object":
        raise ValueError("Choose a supported JSON response format.")

    # Only replace the instruction. Keep native tool calls and their replies together.
    prepared = list(messages)
    for index, message in enumerate(prepared):
        if message.get("role") != "system":
            continue
        content = message.get("content", "")
        if isinstance(content, list):
            content = [*content, dict(type="text", text=guidance)]
        else:
            content = content + "\n\n" + guidance if content else guidance
        prepared[index] = dict(message, content=content)
        break
    else:
        prepared.insert(0, dict(role="system", content=guidance))
    return prepared, {"type": "json_object"} if mode == "json" else None
