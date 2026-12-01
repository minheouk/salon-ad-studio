from nailshot.prompts_image import TIP_ORIENT_EN


# 투명(클리어) 팁: 배경이 비쳐 보여서 놓치기 쉬워요 -> 인식 · 세트 찾기 · 그리기 모두에 같은 규칙
CLEAR_SEE_EN = (
    "CLEAR / TRANSPARENT parts: many nails and tips have parts that are clear jelly with no color of their own - the "
    "background shows through them, so they are visible only by their outline, edges, gloss and highlights. They ARE "
    "part of the nail and of the design: never skip them, never treat them as background, and never describe the "
    "background color or texture seen through them as a nail color or pattern."
)


ANALYSIS_INSTRUCTIONS = (
    "You are a professional nail art analyst. The user uploads an arbitrary photo (a salon photo, an Instagram "
    "screenshot, a product shot, a close-up of a hand, possibly with text, props or several hands). "
    "Find the fingernails and describe the nail design so that a painter can reproduce it exactly on another hand: "
    "base color(s) with specific color names, gradient direction, pattern and where it sits on the nail, decorations "
    "(glitter, foil, chrome, rhinestones, pearls, stickers, 3D charms) with their size and position, and the finish "
    "(glossy, matte, jelly/sheer, cat-eye, chrome). " + CLEAR_SEE_EN + " Say explicitly which part of the nail is "
    "clear (e.g. 'clear free edge with a 3D bow'). If nails differ, describe the main design in design_en and the "
    "accent nails in accent_nails (e.g. 'ring finger: silver glitter'). Ignore skin, rings, background and props. "
    "nail_shape and nail_length describe the design's nails, not the hand: nail_length compared to the fingertip - "
    "short = ends at or just past the fingertip, medium = clearly past it, long = free edge about as long as the "
    "nail bed, extra_long = longer than the nail bed (dramatic stiletto/coffin extensions). "
    "best_region: normalized 0-1 box (x0,y0 = top-left, x1,y1 = bottom-right) around the nails that show the "
    "design most clearly (may include several nails), always including the FULL length of every nail up to its "
    "very tip - never cut off long or pointy tips. summary_ko: one short Korean sentence for the customer "
    "(max 60 characters). design_en: English, 40-90 words. tips_en: [] (empty) unless told otherwise. If no fingernails or nail design are visible, set "
    "has_nails=false, confidence low, and explain briefly in summary_ko."
)




ANALYSIS_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["has_nails", "confidence", "summary_ko", "design_en", "accent_nails", "finish",
                 "nail_shape", "nail_length", "best_region", "hand_index", "hand_reason_ko", "tips_en"],
    "properties": {
        "tips_en": {"type": "array", "items": {"type": "string"},
                    "description": "one description per tip, left to right; empty unless the photo is one tip set"},
        "hand_index": {"type": "integer", "description": "1-based number on the hand contact sheet; 0 if none"},
        "hand_reason_ko": {"type": "string"},
        "has_nails": {"type": "boolean"},
        "confidence": {"type": "number", "description": "0 to 1"},
        "summary_ko": {"type": "string"},
        "design_en": {"type": "string"},
        "accent_nails": {"type": "string", "description": "empty string if all nails are the same"},
        "finish": {"type": "string"},
        "nail_shape": {"type": "string", "enum": ["almond", "oval", "round", "square", "squoval", "coffin",
                                                  "stiletto", "unknown"]},
        "nail_length": {"type": "string", "enum": ["short", "medium", "long", "extra_long", "unknown"]},
        "best_region": {"type": "object", "additionalProperties": False, "required": ["x0", "y0", "x1", "y1"],
                        "properties": {k: {"type": "number"} for k in ("x0", "y0", "x1", "y1")}},
    },
}


LUNA_PLACE_INSTRUCTIONS = """You help place long POINTED press-on nails on a hand photo. Image 1 is the original
photo. Image 2 is the same photo with the program's current placement drawn for each finger: a colored line starting
at a dot (the nail's cuticle center) and going toward the fingertip, labeled T (thumb), I (index), M (middle),
R (ring), L (little). The pointed nail will be laid along that line and extend well beyond the fingertip, so even a
small angle error becomes a big mistake. For every listed finger look at the REAL nail and finger in image 1 and give:
cuticle = the center of that real nail's cuticle edge, direction_point = a point on the finger's center line at the
free edge (fingertip end) of the real nail, so the line cuticle -> direction_point follows exactly the direction the
finger extends. Both as fractions of the image width and height (x, y). needs_fix = false if the drawn line already
starts at the cuticle and follows the finger within a few degrees."""


LUNA_PLACE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["fingers"],
                     "properties": {"fingers": {"type": "array", "items": {
                         "type": "object", "additionalProperties": False,
                         "required": ["finger", "needs_fix", "cuticle", "direction_point"],
                         "properties": {"finger": {"type": "string",
                                                   "enum": ["thumb", "index", "middle", "ring", "little"]},
                                        "needs_fix": {"type": "boolean"},
                                        "cuticle": {"type": "array", "items": {"type": "number"}},
                                        "direction_point": {"type": "array", "items": {"type": "number"}}}}}}}


SCENE_CHOICE_INSTRUCTIONS = (
    " Image 2 is a contact sheet of {n} numbered lifestyle photos (1 to {n}): a woman's hand with manicured nails "
    "holding a drink or an object. Each column is one mood category: {cats}. Photo numbers: {labels}. "
    "Step 1 - choose the category whose mood best matches THIS nail design (its colors, finish and feeling) using "
    "the category names and keywords (e.g. deep red/burgundy, sexy -> red wine; gold, glitter, glamorous -> "
    "sparkling wine; brown, beige, cozy, autumn/winter -> mug; dark brown/black, heavy, classic -> whisky; bright, "
    "fresh, summer, blue/green/neon -> cocktail; purple, pastel, other moods -> perfume). "
    "Step 2 - inside that category choose the ONE photo whose hand pose, nail length and shape, number of visible "
    "nails and composition would show this design best (long pointy design -> a photo with long pointed nails; "
    "art across all nails -> a photo where all five nails are clearly visible). hand_index = that photo's number. "
    "hand_reason_ko: one short Korean reason that names the category (max 50 characters). "
    "Step 3 - restyle that photo for this nail design: scene_drink_en = the new color and look of the drink / "
    "liquid / perfume in the chosen photo, harmonizing with the nail colors (keep the same kind of drink and "
    "vessel; it may become a variant, e.g. rose wine, a blue cocktail, a matcha latte), 15-40 English words. "
    "scene_background_en = the new background (colors, lighting, bokeh, setting and small props) that matches the "
    "nail design's mood and makes the nails stand out, staying believable for that drink, 25-60 English words. "
    "scene_ko = one short Korean sentence summarizing the new drink color and background (max 60 characters). "
    "Image 2 is never the design - analyze the design only from image 1."
)


SCENE_FIELDS = {"scene_drink_en": {"type": "string"}, "scene_background_en": {"type": "string"},
                "scene_ko": {"type": "string"}}


SCENE_ANALYSIS_SCHEMA = {**ANALYSIS_SCHEMA, "required": ANALYSIS_SCHEMA["required"] + list(SCENE_FIELDS),
                         "properties": {**ANALYSIS_SCHEMA["properties"], **SCENE_FIELDS}}


# ---------------------------------------------------------------------------------------------- 팁 모음 (세트 나누기)
# 사진 1장에 네일 팁 세트(5개씩)가 여러 줄 -> ⓪ 인식 모델이 세트마다 팁 5개의 위치를 찾고 -> 세트마다 잘라 1장씩 만들어요
SPLIT_INSTRUCTIONS = (
    "The image shows press-on nail tips arranged in sets: one set = the tips for one hand (usually 5 tips in a "
    "row, thumb to little finger); rows may be diagonal and there may be several sets side by side in one row. "
    "Sets can look very different: straight rows, diagonal rows at any angle, tips that overlap each other like "
    "fanned cards, 4-6 tips per row, on a card, a holder, fabric or a plain backdrop, inside a styled poster or "
    "product photo with text. A row is any line of 4-6 neighbouring tips that touch or overlap. If 8 or more "
    "separate nail tips (not on a hand) are visible, this IS a tip sheet - find the rows and never answer "
    "is_tip_sheet=false. If a row has 6 tips, still return it with all 6 tips. "
    "Find every set. For each set list every tip with its CENTER (x, y), the point at the very end of its FREE "
    "EDGE (ex, ey): the outer end of the nail that sits at the fingertip, i.e. the end pointing the way the finger "
    "extends, and the middle of its CUTICLE BASE (bx, by): the opposite end that sits at the cuticle. The line from "
    "(bx, by) through (x, y) to (ex, ey) is the tip's length axis, cuticle -> fingertip. RULE: for a tip that stands "
    "upright in the photo (its length runs roughly up-down), the free edge is its TOP end (nearer the top of "
    "the image) and the cuticle base is its BOTTOM end - EXCEPT a clearly POINTED tip (stiletto, almond): its sharp, "
    "narrow point is ALWAYS the free edge, even when it points down. For a tip lying sideways, the "
    "free edge is the end where it is narrowest. All coordinates "
    "are normalized 0-1 of the whole image (x right, y down). List the tips in order along the row; the program "
    "orders them by finger itself. " + CLEAR_SEE_EN + " A tip's extent always includes its clear "
    "parts (e.g. a clear free edge with a bow on it), so the CENTER and tip_length must cover the whole tip from "
    "its very end to its base, clear parts included. tip_length = the average length of one tip (normalized to image "
    "height), complete = false only if a tip of the set is cut off by the image edge so badly that its design cannot be "
    "seen, or the set has fewer than 4 visible tips (slight overlap with neighbouring tips is fine). "
    "pointed = true if the tips of this set are clearly POINTED (stiletto or almond: they narrow to a sharp or "
    "soft point at one end); then (ex, ey) of every tip of the set MUST be at that narrow point, even when the "
    "points face DOWN in the photo (sets are often laid with the points down). "
    "shape = the free-edge shape shared by the tips of this set: 'pointed' (stiletto, almond - narrows to a point), "
    "'square' (straight sides, flat free edge with sharp or slightly rounded corners, incl. squoval), "
    "'coffin' (sides taper toward a flat, narrower free edge - ballerina), 'round' (round or oval free edge). "
    "length = 'short' (tip about as long as it is wide or shorter), 'long' (more than about twice as long as wide), "
    "otherwise 'medium'. "
    "summary_ko: short Korean description of the set (max 30 characters). Ignore text, logos, inset photos of "
    "hands, and stray single tips. Order the sets top to bottom, then left to right. If the image is not a "
    "collection of nail tip sets (e.g. one hand, one design), set is_tip_sheet=false and sets=[]."
)


_PT = {"type": "object", "additionalProperties": False, "required": ["x", "y", "ex", "ey", "bx", "by"],
       "properties": {"x": {"type": "number"}, "y": {"type": "number"},
                      "ex": {"type": "number"}, "ey": {"type": "number"},
                      "bx": {"type": "number"}, "by": {"type": "number"}}}


SPLIT_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["is_tip_sheet", "sets"],
    "properties": {"is_tip_sheet": {"type": "boolean"},
                   "sets": {"type": "array", "items": {
                       "type": "object", "additionalProperties": False,
                       "required": ["tips", "tip_length", "complete", "pointed", "shape", "length", "summary_ko"],
                       "properties": {"tips": {"type": "array", "items": _PT}, "tip_length": {"type": "number"},
                                      "complete": {"type": "boolean"}, "pointed": {"type": "boolean"},
                                      "shape": {"type": "string", "enum": ["pointed", "square", "coffin", "round"]},
                                      "length": {"type": "string", "enum": ["short", "medium", "long"]},
                                      "summary_ko": {"type": "string"}}}}},
}


# 세트 하나(세로로 세워 자른 사진)를 luna 가 보고: 손톱 끝이 위/아래 · 팁 모양 · 팁마다 위치와 크기 · 기준 팁
SET_INSPECT_INSTRUCTIONS = (
    "The image shows ONE set of press-on nail tips (one hand), already rotated so that every tip stands upright: "
    "its length axis runs up-down and the tips sit side by side in a row from left to right. "
    "1) free_edge_at_top: true if the FREE EDGE of the tips (the outer end that sits past the fingertip) is at the TOP "
    "of the image and the CUTICLE end at the bottom; false if the free edges point DOWN. Clues: a pointed or "
    "narrower end is the free edge (stiletto, almond, coffin); a flat square end is the free edge of square tips; "
    "the cuticle end is a smooth rounded C-curve; clear/transparent ends are usually the free edge; characters, "
    "text and charms on the tips read upright when the free edge is at the top. Decide for the whole set "
    "(all tips of a set lie the same way). "
    "2) shape = shared free-edge shape: 'pointed' (stiletto, almond), 'square' (incl. squoval), 'coffin' (ballerina), "
    "'round' (round, oval). length = 'short' (about as long as wide or shorter), 'long' (more than about twice as "
    "long as wide), else 'medium'. "
    "3) tips: every tip of the set from LEFT to RIGHT. For each: x = horizontal center, top = y of its upper end, "
    "bottom = y of its lower end (cover the whole tip including clear parts), w = its width at the widest point. "
    "All values normalized 0-1: x and w of the image width, top and bottom of the image height. Ignore neighbouring "
    "sets, text and props that are only partly visible at the image border. "
    "4) reference = 1-based number (left to right) of the ONE tip with the cleanest, most typical outline: fully "
    "visible, not overlapped, no 3D parts or charms sticking out past its edge (prefer middle or ring finger). "
    "5) ref_sample: if a second image with numbered nail OUTLINE SAMPLES is given, the number (1-based, left to right) of the ONE sample whose outline shape is closest to the tips of this set (compare only the outline: pointed/almond/oval/square/coffin, how the free edge and sides narrow; ignore color, size and which way it points); 0 if no samples are given. "
    "note_ko: very short Korean reason for the free-edge decision (max 30 characters)."
)


SET_INSPECT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["free_edge_at_top", "shape", "length", "tips", "reference", "ref_sample", "note_ko"],
    "properties": {
        "free_edge_at_top": {"type": "boolean"},
        "shape": {"type": "string", "enum": ["pointed", "square", "coffin", "round"]},
        "length": {"type": "string", "enum": ["short", "medium", "long"]},
        "tips": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["x", "top", "bottom", "w"],
            "properties": {"x": {"type": "number"}, "top": {"type": "number"}, "bottom": {"type": "number"},
                           "w": {"type": "number"}}}},
        "reference": {"type": "integer"},
        "ref_sample": {"type": "integer"},
        "note_ko": {"type": "string"}},
}


TIPSET_INSTRUCTIONS = (
    " This photo is ONE set of press-on nail tips cut out of a larger sheet: the sharp, non-faded row in the "
    "middle (the faded, whitened surroundings are other sets - ignore them). tips_en: describe EACH tip of the sharp row "
    "separately, in order from the LEFTMOST tip to the RIGHTMOST tip as seen in the photo (for a vertical row: top "
    "to bottom), one entry per tip (usually 5), each 8-30 English words with its colors, pattern, decorations and "
    "finish, so a painter can reproduce every tip exactly. " + TIP_ORIENT_EN + " Describe every tip from its "
    "free edge to its cuticle: say what is at the free edge and what is at the cuticle, e.g. 'free edge: gold "
    "glitter; cuticle half: nude'. " + CLEAR_SEE_EN + " For EVERY tip state its clear part explicitly with its "
    "position and rough share of the length, e.g. 'free edge 40%: clear transparent with a brown 3D bow at the "
    "boundary; cuticle 60%: milky pink with brown dots' - or write 'no clear part'. Do not name fingers. "
    "design_en = the common style of the "
    "set in a few sentences; accent_nails = ''. nail_shape and nail_length describe the tips. best_region = the "
    "whole sharp row."
)


# luna 에 팁을 하나씩 (둘레 하얗게) 보여줄 때 - 엄지 · 검지 · 중지 · 약지 · 새끼를 팁마다 따로 인식하게
TIP_ONE_BY_ONE_EN = (
    " The final image shows the same tips cut out ONE BY ONE, in the same left-to-right order as the row (labelled "
    "1 to 5): in each cut-out only the tip in the middle is sharp and its surroundings (neighbouring tips, the "
    "sheet) are whitened - ignore the whitened parts. Use these cut-outs to tell the tips apart: tips_en[0] "
    "describes cut-out 1 only, tips_en[1] cut-out 2 only, and so on - one entry per cut-out, never mixing details "
    "of neighbouring tips. In each cut-out the TOP is the free edge and the BOTTOM is the cuticle."
)


# ---------------------------------------------------------------------------------------------- 가격표
# 추가 요청 칸에 적은 가격 -> luna 가 읽어서 세트 순서대로 "6.5" 같은 라벨로 (서버는 숫자를 해석하지 않아요)
PRICE_INSTRUCTIONS = """You read a Korean nail shop owner's free-text request that was typed under an uploaded photo of
press-on nail tip sets. The text may contain the total set count, a list of prices (one per tip set, in order),
location-specific price rules and other requests (mood, background, drink ...). Extract set count and prices:

SET COUNT
- Return an explicit total as expected_sets when the owner clearly writes e.g. "총 10세트", "세트 수 10개",
  "예상 세트 수 10개", "네일팁 세트는 10개". Return 0 if absent. Do not treat "5개씩", a set selector
  ("3번 세트") or a price as total count. Remove the count phrase from rest.

RULES FOR A LABEL
- Unit = 10,000 won (만원). Write the number only: no "원", no "만", no currency sign, no comma.
- Always at least one decimal place: 5만원 -> "5.0", 60000원 / 60,000원 / 6만 -> "6.0", 75000 -> "7.5",
  5만 5천원 -> "5.5", 6만5천원 / 육만오천원 / 65,000원 -> "6.5", 77000원 -> "7.7",
  1000원 / 천원 -> "0.1", 12만원 -> "12.0".
- Use a second decimal only when the price needs it: 45500원 -> "4.55". Never round a price.
- A bare small number with a decimal or below 100 (4.5, 7, 5.0) is already in 만원 -> "4.5", "7.0", "5.0".
- A bare number of 1000 or more without a unit is in won -> divide by 10,000 (75000 -> "7.5").
- Korean number words count too (오만원 -> "5.0", 칠만 오천원 -> "7.5").
- Keep the order of untargeted prices. Never invent, merge, sort or drop prices. Prices with an explicit location
  or set target belong only in rules.

POSITIONAL RULES
- Return explicit price assignment rules in rules. Each has selector, number and price.
- Selectors: all, left, right, top, bottom, top_left, top_right, bottom_left, bottom_right, set_number, row_number, column_number.
- Examples: "왼쪽 전체 세트 3만원, 오른쪽 전체 세트 5만원" -> left/3.0 and right/5.0;
  "3번 세트만 4만원" -> set_number, number "3", price "4.0"; "오른쪽 열 5만원" -> column_number, number "2", price "5.0".
- For selectors except set_number, row_number and column_number, number must be "". Rules apply to every matching set.
- Prices without a target stay in prices and are assigned in reading order. No explicit targets -> rules is empty.

WHAT IS NOT A PRICE
- Numbers that describe the picture or the request: years (2026년), dates, counts (촛불 2개, 3세트), sizes (3D, 10cm),
  percentages, set numbers ("1번 세트") etc. If you are not sure a lone number is a price, it is not a price
  unless the owner wrote 가격 / 원 / 만 / 천 / ₩ near it or listed several numbers like a price list.

REST
- "rest" = the original text with prices, total-set phrase and price-rule target phrases removed, keeping all other
  requests word for word in Korean. Clean up leftover commas / slashes. "" if nothing is left."""


PRICE_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["prices", "rest", "rules", "expected_sets"],
    "properties": {
        "prices": {"type": "array", "items": {"type": "string"}, "description": "price labels in 만원, e.g. 6.5"},
        "rest": {"type": "string"},
        "rules": {"type": "array", "items": {"type": "object", "additionalProperties": False,
            "required": ["selector", "number", "price"], "properties": {
                "selector": {"type": "string", "enum": ["all", "left", "right", "top", "bottom", "top_left",
                    "top_right", "bottom_left", "bottom_right", "set_number", "row_number", "column_number"]},
                "number": {"type": "string"}, "price": {"type": "string"}}}},
        "expected_sets": {"type": "integer"}}}


TIP_VERIFY_INSTRUCTIONS = """You check automatic crops of press-on nail tips. Image 1 shows ONE set of tips (usually 5,
thumb to little finger, left to right); each tip has a small red number label placed just beyond its base (cuticle
end), not on the tip. For upright tips the top of the photo is the free edge (fingertip end). The other images are
automatic crops of some tips; a crop can be wrong: cut off at the top, bottom or a side, shifted onto a neighbouring
tip, including part of a neighbour, or missing a clear/transparent free edge.
For EVERY tip number you are asked about:
- crop_ok = true only if its crop shows that whole tip (including clear parts and 3D charms) and nothing of another tip.
- Give that tip's precise position in image 1 as fractions of image 1's width and height (0..1, x then y):
  center = middle of the tip, free_edge = middle of the fingertip end at the very end (include clear parts),
  base = middle of the cuticle end.
- problem_ko = what is wrong with the crop in short Korean ("" if crop_ok).
Look carefully at image 1 itself to find the tip; never guess from the crop alone."""






TIP_VERIFY_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["tips"],
    "properties": {"tips": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["number", "crop_ok", "center", "free_edge", "base", "problem_ko"],
        "properties": {
            "number": {"type": "integer"}, "crop_ok": {"type": "boolean"},
            "center": {"type": "array", "items": {"type": "number"}},
            "free_edge": {"type": "array", "items": {"type": "number"}},
            "base": {"type": "array", "items": {"type": "number"}},
            "problem_ko": {"type": "string"}}}}}}


SPLIT_MORE_TEXT = ("Some tip sets of this image were already found and are covered with flat white bands - ignore the "
                   "white bands. Find every REMAINING set of nail tips that is still visible (coordinates normalized "
                   "to this whole image). If none is left, return is_tip_sheet=true with sets=[].")
