"""Shared field definitions, emitted as JSON by inventory contracts."""


def array(items, **limits):
    return {"type": "array", "items": items, **limits}


def obj(**props):
    return {"type": "object", "required": list(props), "properties": props}


text = {"type": "string"}
num = {"type": "number"}
integer = {"type": "integer"}
box = array(num, minItems=4, maxItems=4)
frame = dict(path=text, time=num, width=integer, height=integer)
view = dict(**frame, group=integer)
region = dict(**view, box=box, label=text, score=num)
crop = dict(**region, crop=text, detail=num, fill=num)
track = dict(
    group=integer,
    id=integer,
    box=box,
    sig=array(num, minItems=1),
    label=text,
    count=integer,
    views=array(obj(**crop), minItems=1),
)
item = dict(
    sku={"type": ["string", "null"]},
    confidence=text,
    category=text,
    box=box,
    label=text,
    sig=array(num, minItems=1),
    count=integer,
)
defs = {
    "files": array(text, minItems=1),
    "frames": array(obj(**frame)),
    "views": array(obj(**view)),
    "objects": array(obj(**region)),
    "segments": array(obj(**crop)),
    "tracks": array(obj(**track)),
    "codes": array(array(text)),
    "matches": array(
        array(
            obj(
                code=text,
                score={"type": ["number", "null"]},
                meta=array({}, minItems=3),
            ),
            minItems=1,
        )
    ),
    "texts": array(array(text)),
    "items": array(obj(**item, group=integer, views=array(obj(**crop)))),
    "after": array(obj(**item)),
    "before": array(obj(**item)),
    "inventory": array(obj(**item, id=text, state=text, misses=integer)),
    "activity": array(obj(time=num, kind=text, box=box)),
    "events": array(obj(time=num, kind=text)),
    "snapshot": obj(
        status=text,
        inventory=array({"type": "object"}),
        changes=array({"type": "object"}),
    ),
}


def contract(k, side, keys, types):
    props = {key: defs.get(key, {"type": types[key]}) for key in keys.split()}
    if (k, side) in [("quality", "output"), ("select", "input")]:
        props["frames"] = array(obj(**frame, blur=num, sharp=num, light=num, delta=num))
    schema = obj(**props)
    if side == "input" and k in ("visual", "barcode", "ocr"):
        props = schema["properties"]
        props["crops"] = array(text)
        if k == "visual":
            props["vectors"] = {"type": "object", "additionalProperties": array(num)}
    if (k, side) == ("visual", "output"):
        schema["properties"]["vectors"] = array(array(num))
    return schema
