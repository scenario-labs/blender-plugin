# SPDX-FileCopyrightText: 2026 Scenario Inc.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Model records, schema hints, lane filtering and ordering.

Service reads and connection-local caches belong to SDKCatalog.
"""

from dataclasses import dataclass, field

from ..scene.panorama_contract import PANORAMA_MODELS

GENERATION_LANES = (
    "image",
    "video",
    "3d",
    "material",
    "audio",
    "render_image",
    "render_video",
    "edit3d",
    "panorama",
)
LANE_CAPS = {
    "image": {"txt2img", "img2img", "video2img"},
    "video": {"txt2video", "img2video", "video2video", "audio2video"},
    "3d": {"txt23d", "img23d"},
    "audio": {"txt2audio", "audio2audio", "video2audio"},
    "render_image": {"img2img"},  # a viewport capture plus style images to a finished still
    "render_video": {"video2video"},  # a playblast plus images to a finished clip
    "edit3d": {
        "3d23d"
    },  # a mesh from the scene to a retextured / remeshed / rigged / animated mesh
}
PATINA_MODELS = ("model_patina-material", "model_patina", "model_patina-material-extract")
# Scenario tags its texture models; the base ones that generate images also join the Materials lane,
# so a new texture model appears there without a plugin release.
TEXTURE_TAG = "sc:texture"
TEXTURE_CAPS = {"txt2img", "img2img"}
# Models that lead their lane whatever Scenario recommends. Other lanes follow Scenario's
# recommendations (RECOMMENDED_LANES), then list the rest by name.
PINNED_MODELS = {
    # PATINA returns full PBR sets the plugin applies as a material, then Scenario Texture;
    # other texture models follow by name.
    "material": [*PATINA_MODELS, "model_scenario-texture"],
    # The Environment lane lists only models with a verified panorama contract.
    # They also keep their capability lanes (Image, Render Image) unchanged.
    "panorama": list(PANORAMA_MODELS),
}
# The capabilities each lane asks Scenario's model recommendations for. Materials and Environment
# keep their pins: recommendations by capability do not single out texture or panorama models.
RECOMMENDED_LANES = {lane: tuple(sorted(caps)) for lane, caps in LANE_CAPS.items()}
# Recommended models of each lane whose descriptions the catalog warm-up reads.
WARM_RECOMMENDED = 5
RENDER_LANES = ("render_image", "render_video")
# The kind of asset each lane produces (image / video / 3d / material / audio). One source of truth.
LANE_KIND = {
    "image": "image",
    "video": "video",
    "3d": "3d",
    "material": "material",
    "audio": "audio",
    "render_image": "image",
    "render_video": "video",
    "edit3d": "3d",
    "panorama": "image",
}


def lane_kind(lane):
    return LANE_KIND.get(lane, "image")


# Most specific lane first, so a texture model reads as material and a mesh edit as 3d.
_KIND_LANES = (
    "material",
    "3d",
    "edit3d",
    "audio",
    "video",
    "render_video",
    "image",
    "render_image",
)


def model_kind(record):
    """The asset kind a catalog model produces, or None when no lane claims it.

    Unlike the displayed lane lists, this ignores deprecation, training and mode
    filters: they hide a model from a picker, not the kind of its results.
    """
    lanes = record.lanes
    return next((LANE_KIND[lane] for lane in _KIND_LANES if lane in lanes), None)


# Video models that address their inputs as @video1 / @image1 in the prompt (Seedance family). The others take plain words.
TAGGED_VIDEO_MODELS = ("seedance",)

# What a mesh from the scene can become, named like Scenario's 3D categories. Each task lists the models that do it,
# best first; a model can serve two tasks (Rodin Bang splits into parts and retextures); "ALL" shows every 3d23d model.
EDIT3D_TASKS = (
    (
        "REMESH",
        "Remesh",
        "Clean quad or triangle topology at a target polycount",
        (
            "model_tripo-retopology-v3",
            "model_tripo-retopology",
            "model_meshy-remesh",
            "model_tencent-smarttopology",
        ),
    ),
    (
        "RETEXTURE",
        "Retexture",
        "New textures and materials for the mesh, from a prompt or a style image",
        # Meshy 7 repaints the whole surface in about a minute on the source's own UVs; applying it in place
        # paints the source's texture back on the head (or the faces selected in Edit Mode). The scene-edit
        # models after it repaint only what the prompt names and keep the face themselves, in 10 to 16 minutes.
        (
            "model_meshy-7-retexture",
            "model_scenario-claude-opus-5-5-3d",
            "model_scenario-gpt6-astra-3d",
            "model_tripo-v3-0-texturing",
            "model_trellis-2-retexture",
            "model_tencent-texture-edit",
            "model_rodin-hyper3d-bang",
            "model_tripo-stylization",
            "model_hitem-3d-multicolor",
            "model_meshy-retexture",
        ),
    ),
    ("UV", "UV Unwrap", "New UV layout", ("model_meshy-uv-unwrap", "model_tencent-uv-unwrapping")),
    (
        "RIG",
        "Rigging",
        "A skeleton and skin weights for a character",
        (
            "model_meshy-rigging",
            "model_tripo-rigging-v2-5",
            "model_tripo-rigging-v1",
            "model_cartwheel-character-rigging",
        ),
    ),
    (
        "ANIMATE",
        "Animate",
        "An animated version of a rigged character",
        (
            "model_uthana-text-to-motion-3.0",
            "model_viggle-text-to-motion",
            "model_meshy-animation",
            "model_cartwheel-text-to-motion",
        ),
    ),
    (
        "PARTS",
        "Parts",
        "Split the mesh into semantic parts",
        (
            "model_tripo-segmentation-v2",
            "model_tripo-segmentation-v1",
            "model_hunyuan-3d-part",
            "model_hitem-3d-split",
            "model_rodin-hyper3d-bang",
        ),
    ),
    ("ALL", "All", "Every model that takes a mesh as input", ()),
)
# Names that mark utilities rather than renderers; kept out of the Render Image list (they still show in Image).
UTILITY_HINTS = (
    "remove background",
    "background remov",
    "upscal",
    "vectoriz",
    "reframe",
    "pixelate",
    "blur",
    "color lut",
    "layerize",
    "image sequence",
)


# Text-to-motion models that join the Animate task without a mesh input: they animate their
# own humanoid skeleton from the prompt alone, and applying the result retargets the clip
# onto the selected character's rig, so nothing is uploaded.
MOTION_MODELS = ("model_uthana-text-to-motion-3.0", "model_viggle-text-to-motion")
# Named choices for a numeric setting whose schema gives only a range, shown in the native
# form with an Other entry that keeps any number. Meshy Animation's actionId picks one of
# 600+ library motions (https://docs.meshy.ai/en/api/animation-library); a few common ones.
PARAM_CHOICES = {
    "model_meshy-animation": {
        "actionId": (
            (0, "Idle", "Idle"),
            (30, "Walk", "Casual_Walk"),
            (341, "Walk and look around", "Walk_Slowly_and_Look_Around"),
            (14, "Run", "Run_02"),
            (16, "Run fast", "RunFast"),
            (509, "Sprint", "Lean_Forward_Sprint"),
            (466, "Jump", "Regular_Jump"),
            (28, "Wave hello", "Big_Wave_Hello"),
            (290, "Wave one hand", "Wave_One_Hand"),
            (298, "Cheer", "Cheer_with_Both_Hands_Up"),
            (41, "Bow", "Formal_Bow"),
            (313, "Talk", "Talk_with_Hands_Open"),
            (22, "Dance", "FunnyDancing_01"),
            (198, "Punch combo", "Punch_Combo"),
            (207, "Roundhouse kick", "Roundhouse_Kick"),
            (60, "Sit down", "Walk_to_Sit"),
            (366, "Fall down", "falling_down"),
        ),
    },
}
OTHER_CHOICE = "OTHER"


def choice_items(model_id, name):
    """Enum items for a setting's named choices, Other last; empty when it has none."""
    choices = (PARAM_CHOICES.get(model_id) or {}).get(name)
    if not choices:
        return []
    return [
        (str(value), label, f"{source} (library ID {value})") for value, label, source in choices
    ] + [(OTHER_CHOICE, "Other ID", "Any library ID, typed in the field beside")]


# Starting values for a model's settings where its schema default gives surprising results in Blender. The
# sidebar, the composer and local MCP all start from them, and only while the schema still accepts the value.
# Rodin's "All" material returns two meshes (a baked Shaded GLB and a PBR GLB); one PBR mesh is what a Blender user expects.
# Tripo P2 picks its own face count, which leaves a character's face soft, and an arbitrary size. 50,000 faces is its
# maximum and keeps the likeness in a file of a few MB; Auto Size returns a character at its real height in meters.
# Tripo P2 Text to 3D starts the same way: a game prop of about 50,000 faces in a 5 MB GLB, at its real size.
# Uthana Text to Motion 3.0 returns only its skeleton and clip: Apply animation keeps none of its mannequin mesh, and
# with the mesh its skin leaves the scene root, which carries the walk, out of the joints.
# Meshy 7 Retexture keeps the source's UVs and returns normal and metallic-roughness maps with its colour, so a kept
# head gets all its own maps back, normals included, at the same 40 CU.
PARAM_OVERRIDES = {
    "model_rodin-hyper3d-v2-5-text-to-3d": {"material": "PBR"},
    "model_rodin-hyper3d-v2-5-text-to-3d-fast": {"material": "PBR"},
    "model_rodin-hyper3d-v2-5": {"material": "PBR"},
    "model_rodin-hyper3d-v2-5-fast": {"material": "PBR"},
    "model_tripo-p2-image-to-3d": {"autoSize": True, "faceLimit": 50000},
    "model_tripo-p2-text-to-3d": {"autoSize": True, "faceLimit": 50000},
    "model_uthana-text-to-motion-3.0": {"animationOnly": True},
    "model_meshy-7-retexture": {"enableOriginalUv": True, "enablePbr": True},
}
# Server minutes the slow Edit 3D models took on a 55,000-triangle character: Claude Opus 5.5 3D at high effort 12
# and 16, GPT-6 Astra 3D 10. The form shows them; the quick models need no warning.
EXPECTED_MINUTES = {
    "model_scenario-claude-opus-5-5-3d": (12, 16),
    "model_scenario-gpt6-astra-3d": (10, 10),
}


def expected_wait(model_id):
    """How long a slow model usually takes, as the form says it, or None."""
    span = EXPECTED_MINUTES.get(model_id)
    if span is None:
        return None
    low, high = span
    minutes = f"{low}" if low == high else f"{low} to {high}"
    return f"Slow: about {minutes} minutes on a 55,000-triangle character"


MULTIVIEW_HINTS = ("multi", "multiview")


def param_override(model_id, name):
    return (PARAM_OVERRIDES.get(model_id) or {}).get(name)


def starting_value(model_id, spec):
    """The curated starting value of one setting of this model, or None.

    None when the table names none, or when the model's current schema no longer accepts it.
    """
    value = param_override(model_id, spec.name)
    return value if value is not None and spec.accepts(value) else None


@dataclass
class ModelRecord:
    id: str
    name: str
    short_description: str = ""
    capabilities: tuple = ()
    tags: tuple = ()
    type: str = ""
    status: str = ""
    privacy: str = ""
    raw: dict = field(default_factory=dict)

    @classmethod
    def from_api(cls, data):
        return cls(
            id=data.get("id", ""),
            name=data.get("name") or data.get("id", ""),
            short_description=data.get("shortDescription") or "",
            capabilities=tuple(
                c if isinstance(c, str) else c.get("type", "")
                for c in data.get("capabilities") or ()
            ),
            tags=tuple(data.get("tags") or ()),
            type=data.get("type") or "",
            status=data.get("status") or "",
            privacy=data.get("privacy") or "",
            raw=dict(data),
        )

    @property
    def parameters(self):
        """The parameter schema. REST records carry it under `inputs` (`parameters` is often an empty dict)."""
        params = self.raw.get("parameters")
        if isinstance(params, list) and params:
            return list(params)
        return list(self.raw.get("inputs") or [])

    @property
    def ui_config(self):
        return dict(self.raw.get("uiConfig") or {})

    @property
    def deprecated_successor(self):
        for tag in self.tags:
            if tag.startswith("deprecated:"):
                return tag.split(":", 1)[1] or None
        return None

    @property
    def lanes(self):
        caps = set(self.capabilities)
        lanes = {lane for lane, wanted in LANE_CAPS.items() if caps & wanted}
        if is_texture_model(self):
            lanes.add("material")
        if self.id in PANORAMA_MODELS:
            lanes.add("panorama")
        if self.id in MOTION_MODELS:
            lanes.add("edit3d")
        return lanes


def is_texture_model(record):
    """PATINA, or a base model Scenario tags as a texture model that generates images.

    Trained texture models carry the same tag; they stay out, as in every base lane.
    """
    if record.id in PATINA_MODELS:
        return True
    return (
        TEXTURE_TAG in record.tags
        and bool(TEXTURE_CAPS.intersection(record.capabilities))
        and not is_trained(record)
    )


def is_utility(record):
    text = (record.name + " " + record.short_description[:60]).lower()
    return "tool" in record.tags or any(hint in text for hint in UTILITY_HINTS)


# Kinds of model records outside the shared base catalog, classified from REST fields only.
TRAINED_LORA = "lora"
TRAINED_COMPOSITION = "composition"
PRIVATE_CUSTOM = "custom_private"
TRAINED_UNSUPPORTED = "unsupported"
TRAINED_KINDS = (TRAINED_LORA, TRAINED_COMPOSITION, PRIVATE_CUSTOM, TRAINED_UNSUPPORTED)
# Kinds a later route may run through a compatible base model's REST schema (#97).
USABLE_TRAINED_KINDS = (TRAINED_LORA, TRAINED_COMPOSITION)
# Kinds the base lanes and picker leave out, as the former blanket LoRA exclusion did. A private
# custom model is an ordinary runnable model and keeps its former lane and picker behavior.
EXCLUDED_KINDS = (TRAINED_LORA, TRAINED_COMPOSITION, TRAINED_UNSUPPORTED)


def trained_kind(record, *, private_list=False):
    """Classify a model record by its REST `type`, training lineage and privacy.

    A plain record is a `custom` type (or one without a type, in older
    synthetic records) with no parent, training images or concepts. Returns
    None for a plain record that is not private. Otherwise returns one of
    TRAINED_KINDS:

    - lora: a `*-lora` type (Flux, Flux 2, Kontext, Krea, Qwen and Z-Image LoRAs);
    - composition: a `*-composition` type, which combines LoRA concepts;
    - custom_private: a plain record that is private. Either its `privacy`
      field says so or, with `private_list`, the selected scope's private model
      list returned it, whatever its privacy field says;
    - unsupported: any other type (for example a voice clone or a hosted base
      type), a type that is not a string, or a `custom` record trained on a
      parent model.

    A kind is not a route. Running a LoRA or composition needs a base model
    whose own REST schema declares a compatible model input; no route is
    inferred from names or remote-MCP metadata.
    """
    raw = record.raw
    kind = record.type or "custom"
    if not isinstance(kind, str):
        return TRAINED_UNSUPPORTED
    if kind.endswith("-composition"):
        return TRAINED_COMPOSITION
    if kind.endswith("-lora"):
        return TRAINED_LORA
    if kind != "custom" or any(
        raw.get(name) for name in ("parentModelId", "trainingImagesNumber", "concepts")
    ):
        return TRAINED_UNSUPPORTED
    if private_list or record.privacy == "private":
        return PRIVATE_CUSTOM
    return None


def is_trained(record):
    """True for records the base lanes and picker do not list.

    This covers LoRAs, compositions and other trained or unsupported types,
    which need a verified route before they can run. A private custom model
    is an ordinary runnable model and stays listed, as before.

    This is a lane filter, not a trained-model test: it is also true for
    hosted base types such as `flux.1-pro` and false for custom_private.
    Routing selects trained models with trained_kind and USABLE_TRAINED_KINDS.
    """
    return trained_kind(record) in EXCLUDED_KINDS


def trained_models(private_records, public_records):
    """(kind, record) pairs to offer later, in listing order and unique by ID.

    Every record of the selected scope's private trained list comes first, so
    its kind can explain an unavailable model; a plain record from that list
    is custom_private (trained_kind with `private_list`). Public records add
    only LoRAs and compositions; public base models stay in the lane lists.
    """
    result, seen = [], set()
    for record in private_records:
        if record.id not in seen:
            seen.add(record.id)
            result.append((trained_kind(record, private_list=True), record))
    for record in public_records:
        kind = trained_kind(record)
        if record.id not in seen and kind in USABLE_TRAINED_KINDS:
            seen.add(record.id)
            result.append((kind, record))
    return result


def current_model(model_id, retired):
    """The model that now stands for `model_id`, following `retired` replacements, or None.

    `retired` maps a retired model ID to the replacement Scenario named, or None.
    A retirement without a replacement, or a cycle of them, leaves no model.
    """
    seen = set()
    while model_id in retired:
        if model_id in seen:
            return None
        seen.add(model_id)
        model_id = retired[model_id]
        if model_id is None:
            return None
    return model_id


def replace_retired(model_ids, retired):
    """Model IDs with each retired model replaced in its place, each model once."""
    current = (current_model(model_id, retired) for model_id in model_ids)
    return list(dict.fromkeys(model_id for model_id in current if model_id is not None))


def pinned_models(retired=None):
    """Every lane's pinned model IDs, a retired one replaced in its place, each once."""
    return replace_retired(
        (model_id for pins in PINNED_MODELS.values() for model_id in pins), retired or {}
    )


def lane_order(lane, retired=None, recommended=None):
    """Model IDs that lead `lane`, in order: its pins, then Scenario's recommendations.

    `retired` maps a retired model ID to its replacement or None; a retired pin's
    replacement takes its place. `recommended` maps a lane to the model IDs
    Scenario recommends for it, best first; without them, the lane keeps its pins.
    """
    pins = replace_retired(PINNED_MODELS.get(lane, []), retired or {})
    ranked = (recommended or {}).get(lane, ()) if lane in RECOMMENDED_LANES else ()
    return list(dict.fromkeys([*pins, *ranked]))


def models_for_lane(lane, records, retired=None, recommended=None):
    """Filter records usable in `lane`, trained and deprecated models removed.

    The lane_order models lead, the others follow by name: with no
    recommendation, pins first and then names.
    """
    rank = {
        model_id: index for index, model_id in enumerate(lane_order(lane, retired, recommended))
    }
    usable = [
        r
        for r in records
        if lane in r.lanes
        and r.deprecated_successor is None
        and r.status in ("", "trained")
        and not is_trained(r)
    ]
    if lane == "panorama":
        usable = [r for r in usable if r.id in PANORAMA_MODELS]
    elif lane == "render_image":
        usable = [r for r in usable if not is_texture_model(r) and not is_utility(r)]
    return sorted(usable, key=lambda r: (rank.get(r.id, len(rank)), r.name.lower()))


def recommended_warmup(records, recommended, count=WARM_RECOMMENDED):
    """IDs of the first `count` recommended models each recommending lane lists, each once."""
    ids = []
    for lane in RECOMMENDED_LANES:
        ranked = set((recommended or {}).get(lane, ()))
        listed = [r.id for r in models_for_lane(lane, records, recommended=recommended)]
        ids.extend([model_id for model_id in listed if model_id in ranked][:count])
    return list(dict.fromkeys(ids))


def edit3d_task(task_id):
    return next((t for t in EDIT3D_TASKS if t[0] == task_id), EDIT3D_TASKS[-1])


def edit3d_models(task_id, records, retired=None, recommended=None):
    """Models for one task, best first; ALL lists every 3d23d and text-to-motion model in lane order."""
    usable = models_for_lane("edit3d", records, retired, recommended)
    if task_id == "ALL":
        return usable
    wanted = list(edit3d_task(task_id)[3])
    by_id = {r.id: r for r in usable}
    return [by_id[m] for m in wanted if m in by_id]


def tagged_video_model(model_id):
    return any(hint in (model_id or "").lower() for hint in TAGGED_VIDEO_MODELS)


def mesh_param(record):
    """Name of the parameter that takes the input mesh (kind 3d), or None."""
    for raw in record.parameters:
        if raw.get("type") in ("file", "file_array") and (raw.get("kind") or "").lower() == "3d":
            return raw.get("name")
    return None
