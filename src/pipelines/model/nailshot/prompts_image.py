"""이미지 모델(gpt-image) 프롬프트 문장."""



CLEAR_PAINT_EN = (
    " Where the design (or a tip description) says a part is clear / transparent, paint that part as glossy clear "
    "gel through which this hand's own natural nail shows (pinkish nail bed, natural free edge) - not the background "
    "color of image 2, not white, not grey and not the old polish (remove the old color there too). Decorations on a "
    "clear part (bows, lace, charms, dots, stickers) sit on top of the clear gel exactly where described."
)


# '글자 · 로고 · 워터마크 금지'는 새로 생기는 것만 막아요. 손톱 디자인 안의 캐릭터 · 글자 · 로고 · 모티프는 그대로 옮겨요
#   (올리는 팁 · 디자인 사진은 사용 허가를 받은 것 - 디자인은 바꾸지 않고 그대로)
NAIL_ART_KEEP_EN = (
    " This ban never applies to the nail design itself: characters, letters, logos and motifs that are part of the "
    "nail art in the design images are copied onto the nails exactly as they are - never removed, blurred, "
    "simplified, replaced or changed."
)


# 스티커 느낌 없애기 (LOOK 블록): 빛 방향 · 큐티클 접촉 그림자 · 곡면 하이라이트 · 실제 사진 질감을 구체적으로
# settings.yaml request.look_block: false 로 끌 수 있어요. 켜면 "Photo-real, premium advertising photo." 문장은 빼요.
LOOK_EN = (
    " LOOK: each nail is a real gel press-on worn on this finger, not a flat picture or sticker: it starts at the "
    "cuticle, follows the side walls and curves with the nail plate. Light falls on the nails from the same direction "
    "and with the same softness as on the skin in image 1; one soft highlight bends along each nail's curve. A thin "
    "soft shadow sits where the nail meets the cuticle and the side skin. Keep the skin as soft as in image 1 - do "
    "not add pores or extra skin detail. Like a real camera photo: sharp focus on the nails, slight natural grain, "
    "no CG look.")


PHOTO_REAL_EN = " Photo-real, premium advertising photo."

NAIL_TIP_EN = {"stiletto": "sharp pointed", "almond": "softly pointed", "coffin": "flat, tapered (ballerina)",
               "square": "straight, square", "squoval": "squared with soft corners", "oval": "rounded oval",
               "round": "round", "unknown": "natural"}


# 팁 끝 모양 통일: 세트 팁의 손톱 끝 모양을 이름 + 설명으로 Image-2 에 못 박아요 (장면 사진 · 동그란 사진 모두)
TIP_SHAPE_LOCK = True

TIP_SHAPE_EN = {
    "square": "SQUARE - perfectly straight, flat free edge with sharp 90-degree corners, straight parallel side walls",
    "squoval": "SQUOVAL - straight flat free edge with only slightly softened corners, straight side walls",
    "round": "ROUND - the free edge is an even semicircle following the fingertip, side walls straight",
    "oval": "OVAL - long side walls that curve evenly into an egg-shaped rounded free edge",
    "almond": "ALMOND - side walls taper gradually to a narrow, softly rounded point at the center",
    "coffin": "COFFIN (BALLERINA) - side walls taper inward and end in a straight, flat, narrow free edge with crisp corners",
    "stiletto": "STILETTO - side walls taper sharply all the way to a sharp point",
}


POINTED_EN = (
    " POINTED NAILS ({shape}): these are long pointed press-on tips. Every nail must be ONE smooth tapered nail that "
    "starts at the cuticle of the real nail and narrows to a single point exactly on the finger's center line, "
    "pointing straight along the direction the finger extends (continue the line from the cuticle through the middle "
    "of the real nail). The laid cut-outs are only approximate: correct each one's angle, position and taper as "
    "needed so the point is centered and aligned with its own finger and the nail sits flush on the nail bed - never "
    "bend the point sideways, never cut it short, blunt or square it. Keep the tip's full length extending beyond the "
    "fingertip (repaint whatever is behind the extension) and keep every motif of the design at the same relative "
    "place along the nail (studs, dots, letters, charms stay at the same fraction from cuticle to point, letters run "
    "along the nail)."
)


POINTED_THUMB_EN = (
    " THUMB (pointed set): the thumb is usually seen at an angle or from the side, so its laid cut-out is only a hint "
    "for the design. Re-render the thumb nail much more freely than the other nails: give it the same pointed shape "
    "and a full length that suits the thumb, with the point aimed exactly along the thumb's direction, sitting flush "
    "on the thumb's own nail bed from its cuticle, with correct perspective, curvature, shading and highlights - "
    "change its outline, angle, size and position as much as needed so it looks naturally worn, while keeping its "
    "design (colors, motifs and their order from cuticle to point)."
)


THUMB_FREE = True            # 엄지는 모델이 다른 손가락보다 더 많이 관여해서 다시 그려요 (모든 팁 모양)

THUMB_FREE_EN = (
    " THUMB - re-render it, do not copy the pasted cut-out: the thumb sits at a different angle from the other "
    "fingers (often turned toward the camera at an angle or seen partly from the side), so in image 1 its tip is "
    "pasted only FAINTLY as a rough hint of where it goes and which design it has. Paint the thumb nail anew, much "
    "more freely than the other nails: it must sit flush on the thumb's own nail bed, start at the thumb's cuticle, "
    "follow the thumb's direction, width and curvature, with correct perspective/foreshortening for this view, and "
    "the same lighting, shading, gloss and skin contact as the other nails - like a real press-on worn on that thumb, "
    "never a flat sticker or a cut-out pasted on top. Change its outline, angle, size and position as much as "
    "needed for that, while keeping its design (colors, motifs, charms and their order from cuticle to free edge) "
    "and the set's nail shape and length."
)


SCENE_PROMPT = (
    "Image 1 is a lifestyle photo of a woman's hand holding {obj}. Image 2 is a nail art design reference. "
    "Edit image 1 in three ways and keep everything else. "
    "(1) NAILS: completely replace the old nail polish on every visible fingernail with the nail design from image "
    "2 - the same base colors, patterns, decorations, finish and accent nails, adapted to each nail's angle, "
    "curvature and the photo's lighting, with realistic gloss and clean cuticle lines. No trace of the old nail "
    "color may remain. Copy the nail design EXACTLY as it is in image 2 - do not change, simplify, restyle, "
    "recolor, add to or invent any part of it, and never shift its colors toward the new drink or background "
    "(the drink and background are changed to suit the nails, never the other way round)." + CLEAR_PAINT_EN + " {nails} "
    "(2) DRINK: change the color of the {drink_word} to: {drink}. Keep the same glass/cup/bottle shape, liquid "
    "level, garnish position, bubbles, foam, reflections and refraction - only its color and look change. "
    "(3) BACKGROUND: replace the background with: {bg}. Keep a similar camera angle and shallow depth of field so "
    "the hand and drink stay sharp and the nails are the focal point. "
    "Keep the hand, finger positions, pose, skin tone, rings and bracelets, the held object and the framing exactly "
    "as in image 1. Photo-real, premium advertising photo. Absolutely no text, letters, brand or shop names, "
    "banners, captions, watermarks or logos anywhere in the image." + NAIL_ART_KEEP_EN + " No extra fingers."
)


OWN_SHAPE_TIP_EN = (
    "Each nail takes the outline, free-edge shape and length of its OWN tip image (the whole tip from its top end to "
    "its bottom end becomes the nail from the fingertip to the cuticle), so the WHOLE design is visible along the full "
    "nail; nails stay fully inside the picture.")


OWN_SHAPE_WORN_EN = (
    "Each nail takes the outline, free-edge shape and length of the SAME finger's nail in image 2, so the WHOLE design "
    "is visible along the full nail; nails stay fully inside the picture.")


# 팁 세트 장면: 프로그램이 팁을 레퍼런스 손톱 자리에 대략 얹어 둔 사진 -> Image-2 가 레퍼런스 손톱에 자연스럽게 녹여요
SET_ORIGINAL_REF = True       # Image-2 에 올린 팁 세트 원본 사진도 보내서, 잘라낸 팁 대신 원본을 보고 손톱을 다듬어 그리게 해요

PARTIAL_COVER_EN = (
    " PARTIAL DESIGNS: many tips are decorated only on PART of the nail (e.g. a pattern only near the free edge, "
    "a charm in one spot, a clear or plain area near the cuticle). Keep every plain / clear / bare area exactly as "
    "plain as on that tip - never spread a pattern, glitter or color over the whole nail, and never invent decoration "
    "where the tip has none. Every 3D charm (bows, figures, rhinestones, pearls) must appear on its own nail in the "
    "same spot - never drop it.")


ORIGINAL_SET_EN = (
    " ORIGINAL TIP SET - THE TRUE SOURCE: image {n} is the photo of this press-on tip set (cut from the customer's "
    "photo; everything that is not one of these 5 tips - neighbouring sets, labels, background - has been blanked out), "
    "with the tips side by side from left to right = 1 thumb, 2 index, 3 middle, 4 ring, 5 little finger "
    "(free edge at the top). The program's cut-outs (laid FAINTLY in image 1 and shown one by one) were cut "
    "automatically and can be WRONG: cropped or clipped edges, wrong outline, missing or squashed parts, stretched or "
    "tilted design, background or neighbouring tips mixed in. Use the cut-outs ONLY to know which finger gets which "
    "tip. For every nail, look at that tip in the ORIGINAL photo and take its real design from there - the complete "
    "design with its true proportions, colors, translucency, glitter, patterns, characters and 3D charms (bows, "
    "rhinestones, pearls, raised figures) intact and in the same places from cuticle to free edge, and the tip's own "
    "nail shape and length. Then refine it so it sits naturally on this hand's own nail: correct perspective, "
    "curvature and lighting, clean outline, no cut-out edges, seams, halos or background bits. Do not copy the "
    "mistakes of the cut-outs." + PARTIAL_COVER_EN
)


GUIDE_ORIGINAL_RATIO = 0.8    # 동그란 사진: settings.yaml banner.guide_original_ratio 가 없을 때 기본값 (원본 80%)
GUIDE_ORNAMENT_ORIGINAL_RATIO = 0.7   # 동그란 사진: 장식(비즈 · 진주 · 큐빅 · 참 · 캐릭터) 있는 손가락만 원본 비율 (guide_ornament_original_ratio 기본값)
# 동그란 사진: 장식(흰 리본 · 참)이 맨 손톱 위에 반투명하게 비친 '젤리 유령'으로 그려지는 일이 있었어요 (43.png 검지)
GUIDE_ORNAMENT_SOLID_EN = (
    " SOLID ORNAMENTS: {fingers} carry raised ornaments (bows, charms, characters, beads). Draw each ornament as a "
    "solid, opaque 3D piece sitting ON TOP of the nail, with its own color (a white bow stays milky white, never "
    "see-through pink), its own highlight and a small contact shadow on the nail - never a faded, translucent, "
    "jelly-like or flat ghost of it, even where the rough paste in image 1 looks pale or blurry there. Its print "
    "(e.g. leopard spots on a bow) stays on the ornament itself; the rest of the nail keeps the tip's own pattern.")


# 장면 · 동그란 사진: 입체 장식(비즈 · 큐빅 · 진주 · 참 · 캐릭터)이 손톱에 그린 무늬처럼 평면으로 나오던 문제 (43.png)
#   - 장면 프롬프트에는 SOLID 문장이 없었고, '정확히 복사(EXACT COPY)' 지시가 위에서 찍은 평면 팁 사진을 질감처럼 옮기게 했어요
# 입체 장식이 있는 '부분'만 (엄지 ~ 새끼 어느 손가락이든): 손톱 전체가 아니라 그 구간만 입체, 나머지는 평면 그대로
ORNAMENT_AREAS_EN = (
    " 3D ORNAMENT AREAS (measured with the free edge up: 0% = free edge, 100% = cuticle): {areas}. Only these areas "
    "hold raised ornaments. The rest of those nails and every other nail stay flat polish exactly as in their tip "
    "images - never raise, add or move an ornament anywhere else.")

SCENE_ORNAMENT_SOLID_EN = (
    " SOLID 3D ORNAMENTS: each ornament in those areas is a real object glued ON TOP of the nail, not part of the "
    "polish: rhinestones and crystals are faceted stones with sharp sparkle points and darker facets in a thin metal "
    "setting; pearls and beads are round balls with a bright highlight and a shadow underneath; charms, bows, "
    "characters and sculpted shapes have visible thickness and side walls; clear or jelly pieces stay see-through but "
    "thick, with a bright rim highlight and refraction at their edges. Every ornament catches this photo's light and "
    "casts a small contact shadow on the nail. Never paint, print, outline or flatten an ornament into the polish, "
    "and never draw it as a faded, jelly-like ghost.")

ORNAMENT_EXACT_3D_EN = (
    " 3D EXCEPTION TO EXACT COPY ({fingers}, ornament areas only): the tip images are flat photos taken from above, "
    "so for these raised ornaments 'exact' means the exact shape, count, size, color and position - NOT their flat look. Re-draw each "
    "ornament's volume, highlights and shadow in this photo's light and perspective. Everything else on the nails "
    "(base color, patterns, glitter, letters) is still copied exactly.")

# 장면: 입체 장식 부분만 모양 출처를 [그 손가락 팁 사진 + 원본 세트 사진] 으로 (동그란 사진은 자리만)
#   동그란 사진은 모델이 한 번 다시 그린 그림이라 장식이 납작해져 있어요 - 그걸 따라 그리면 평면이 돼요
SCENE_ORNAMENT_SOURCE_EN = (
    " 3D ORNAMENT SOURCE: image {o} is the original tip-set photo (tips from the left = thumb, index, middle, ring, "
    "little finger). For the raised ornaments ONLY (beads, rhinestones, pearls, charms, characters) in the 3D ORNAMENT "
    "AREAS of {fingers}, take "
    "each ornament's shape, size, count, color and stones only from that finger's own tip image and the same tip in "
    "image {o}. For these ornaments, use the worn example{worn} only to see where the nail sits - never copy an "
    "ornament's shape, size or flat look from it. Everything else on every nail (base color, patterns, glitter, nail direction "
    "and length) follows the rules above as before, and image {o} is not used for it. Image {o} shows the tips "
    "standing upright: never use it for which way an ornament lies on its nail - placement and direction come from "
    "the tip images and the PLACEMENT values.")

# 동그란 사진(방향 고정): 입체 장식 부분만 모양 출처 = [그 손가락 팁 사진 + 원본 세트 사진]. 방향 · 위치 · 나머지는 붙인 팁 그대로
GUIDE_ORNAMENT_SOURCE_EN = (
    " 3D ORNAMENT SOURCE: image {o} is the original tip-set photo (tips from the left = thumb, index, middle, ring, "
    "little finger), sharper than the pasted tips. For the raised ornaments ONLY (beads, rhinestones, pearls, charms, "
    "characters) in the 3D ORNAMENT AREAS of {fingers}, take each ornament's shape, size, count, color and stones from "
    "that finger's tip image and the same tip in image {o} - if a pasted tip in image 1 shows that ornament blurred, "
    "cut off or missing, rebuild it from image {o}. The tips in image {o} stand upright and are not turned like the "
    "hand: never take any direction, nail outline, length or other part of the design from image {o}. Where each "
    "ornament sits and which way it lies, and everything else on every nail, stay exactly as pasted in image 1 "
    "(DIRECTION LOCK).")

# 장면 고르기: 엄지에 입체 장식이 있으면 엄지가 보이는 장면을 먼저 (엄지가 안 보이면 그 장식이 결과에서 빠져요)
THUMB_SCENE_EN = (
    " THUMB ORNAMENT: candidates marked [thumb visible] show the thumb nail; all others hide it. If the THUMB tip "
    "(tip 1) carries a raised 3D charm, character, bow, pearl or gem cluster, prefer a [thumb visible] candidate whose "
    "mood still fits the design - with a hidden thumb that ornament would be missing from the photo.")


ORNAMENT_ORIGINAL_EN = (
    " ORNAMENT FINGERS FOLLOW THE ORIGINAL PHOTO: {fingers} carry beads, pearls, rhinestones, charms or a raised "
    "character. For these fingers ONLY, take the whole design - base color, pattern and every ornament with its exact "
    "shape, size, count, color and position from cuticle to free edge - from that tip in the original photo "
    "({ref}, counted from the left: 1 thumb ... 5 little finger). Their cut-outs are only a guide for which finger "
    "it is and which way the nail points; where a cut-out and {ref} disagree for these fingers, follow {ref}. "
    "Never simplify, merge or swap these ornaments for a different shape (a bow stays the same bow, a character "
    "stays the same character).")

ORIGINAL_MID_EN = (
    " ORIGINAL TIP SET: image {n} is the ORIGINAL photo of this press-on tip set as the customer uploaded it, with the "
    "tips side by side from left to right = 1 thumb, 2 index, 3 middle, 4 ring, 5 little finger (free edge at the "
    "top). Use BOTH sources: the program's cut-outs (laid in image 1 and shown one by one) for which finger gets which "
    "tip and how each design is laid out along the nail, and the ORIGINAL photo to see the true colors, translucency, "
    "glitter and 3D charms and to correct anything the automatic cut-outs got wrong (clipped edges, wrong outline, "
    "missing or squashed parts, tilted design, background or neighbouring tips mixed in). Then refine each nail so it "
    "sits naturally on this hand's own nail, with no cut-out edges, seams, halos or background bits."
)


ORIGINAL_LOW_EN = (
    " ORIGINAL TIP SET: image {n} is the ORIGINAL photo of this press-on tip set (left to right = 1 thumb ... 5 little "
    "finger, free edge at the top). The program's cut-outs are the main source of each design; look at the original "
    "photo only to fix obvious cutting mistakes (clipped edges, missing parts, background bits) and to check charms "
    "and colors."
)


# 비율(%) 대신 '무엇을 어디서 가져올지' 규칙 (모델은 40% / 60% 같은 가중치를 해석하지 못해요)
#   비율 설정(guide_original_ratio · original_ratio)은 0~33 / 34~66 / 67~100 구간으로 규칙을 고르는 데만 써요
ORIGINAL_SOURCES_HIGH_EN = (
    " SOURCES: which finger gets which tip = the cut-outs. Everything about each tip's design - colors, finish, "
    "translucency, glitter, patterns, characters, 3D charms and where they sit, nail shape and length - = the original "
    "photo (image {n}). If the two disagree, follow image {n}.")


ORIGINAL_SOURCES_MID_EN = (
    " SOURCES: which finger gets which tip, which way it points and how the design is laid out along the nail = the "
    "cut-outs. Colors, finish, translucency, glitter and 3D charms = the original photo (image {n}). Where a cut-out "
    "is clearly clipped, missing a part or has background mixed in, restore that part from image {n}.")


ORIGINAL_SOURCES_LOW_EN = (
    " SOURCES: which finger gets which tip, direction, layout and details = the cut-outs. Use image {n} only to "
    "restore what a cut-out clearly lost (a clipped edge, a missing charm) and to check colors.")


SCENE_STRICT_EN = "never redesign, simplify or recolor it, and "     # 장면 프롬프트의 엄격한 문장 (자연스러움 높으면 빼요)

SCENE_NATURAL_MID_EN = (
    " NATURAL FIT (balanced): keep every design clearly recognizable - the same base color, finish, main motifs, "
    "charms and where they sit along the nail - but do NOT copy the reference images pixel by pixel. Re-draw each nail as "
    "a real press-on worn on this hand: its outline, curvature, side walls and perspective follow the hand's own nail "
    "and this camera angle, with the photo's light, gloss, shading and a soft contact shadow at the skin. Small "
    "details may be redrawn slightly so they wrap naturally around the curved nail. No hard cut lines, flat "
    "rectangles, halos, floating parts or mismatched lighting."
)


SCENE_NATURAL_HIGH_EN = (
    " PRIORITY - NATURAL LOOK FIRST: the most important thing is that the nails look like a real, freshly done "
    "manicure on this hand in this photo - never like stickers or cut-outs. Keep each nail's design recognizable (the "
    "same base color, finish, main motifs and where they sit along the nail), but tiny details may be softened or "
    "simplified when that makes the nail look more natural. Give every nail a real nail shape that grows from the "
    "cuticle and sits flush on the finger, smooth side walls, natural curvature and correct perspective for this "
    "view, a glossy gel surface with highlights and shading from the photo's light, and a soft contact shadow where "
    "it meets the skin. Blend all edges - no hard cut lines, flat rectangles, floating parts, halos or mismatched "
    "lighting."
)


SCENE_EXACT_EN = (" EXACT COPY: copy every design exactly as in the references - never redesign, simplify or "
                  "recolor it.")


SCENE_FROM_GUIDE_PROMPT = (
    "Image 1 is a lifestyle photo of a woman's hand holding {obj}. Give its nails a new press-on tip set and edit it "
    "in three ways, keeping everything else. "
    "(1) NAILS: {refs} The fingers of image 1 that get a nail: {fingers}{missing}. Put each finger's design on the SAME "
    "finger of image 1 (the thumb's design on the thumb, the index finger's on the index finger, ...). Match fingers by "
    "which finger they are, never by where they sit in the picture - the photos have different hands, poses and angles. "
    "Never move, swap or mirror designs between fingers and never add the design of a finger that is not listed. Paint "
    "every listed nail as a real press-on worn on this hand's OWN nail: it starts at this finger's cuticle and follows "
    "its side walls, curvature, angle and perspective, with the tip set's nail shape and length (longer tips reach "
    "past the fingertip - repaint what is behind them; where a tip is shorter, show bare fingertip skin), this photo's "
    "light, gloss, shadows and a soft contact shadow, and no trace of the old polish. Keep each design's colors, "
    "finish, translucency, patterns, 3D charms, characters and letters and where they sit along the nail (fingertip "
    "part at the fingertip, cuticle part at the cuticle), and never shift its colors toward the new drink or "
    "background." + CLEAR_PAINT_EN + " "
    "{drink_part}(3) BACKGROUND: replace the background with: {bg}. Keep a similar camera angle and shallow depth of "
    "field so the hand and drink stay sharp and the nails are the focal point. "
    "Keep the hand, finger positions, pose, skin tone, rings and bracelets, the held object and the framing exactly "
    "as in image 1. Photo-real, premium advertising photo. Absolutely no text, letters, logos, captions or "
    "watermarks anywhere in the image." + NAIL_ART_KEEP_EN + " No extra fingers."
)


SCENE_REF_GUIDE_EN = (
    "Image {g} shows this SAME tip set already worn on another {side} hand - thumb, index, middle, ring and little "
    "finger each wearing its own tip, the right way up (free edge at the fingertip) and in the right shape: read from "
    "it which design goes on which finger and how each looks when worn. Copy only its nails, never its hand, pose, "
    "mirror or background. "
)


SCENE_REF_ORIGINAL_EN = (
    "Image {o} is the ORIGINAL photo of the tip set as the customer uploaded it, the tips side by side from left to "
    "right = 1 thumb, 2 index, 3 middle, 4 ring, 5 little finger (free edge at the top): the true colors, details and "
    "charms of every tip. "
)


SCENE_DRINK_KEEP = ("(2) DRINK: keep the {drink_word} exactly as in image 1 - the same color, glass, liquid level, "
                    "garnish, bubbles, foam and reflections. ")


# 팁 비율대로 손톱 길이를 바꿨을 때 (TIP_KEEP_LENGTH) 장면 · 동그란 사진 프롬프트에서 바꿔 끼우는 문장
OUTLINE_FOLLOW_EN = "follow the real nail's outline, free edge, curvature, angle and perspective"

OUTLINE_KEEP_LEN_EN = ("keep each nail's LENGTH and free-edge shape exactly as laid in image 1 (they come from its "
                       "press-on tip) while following the real nail's cuticle, side walls, curvature, angle and perspective")


TIP_LENGTH_EN = (
    " NAIL LENGTH: the laid tips already have their final length. Where a tip is shorter than the hand's original nail, "
    "the rest of the original nail is gone - show natural bare fingertip skin there (no old polish, no gap, no grey, "
    "white or silver band). Where a tip reaches past the original nail, it extends beyond the fingertip like a long "
    "press-on nail: repaint whatever is behind it (skin, glass, drink, background) so it sits naturally in the scene."
)


# 참조용 손(거울 잡은 손)에 팁 씌우기 - Image-2 저렴한 품질. 팁은 프로그램이 이미 손톱 자리에 순서 · 방향대로 붙여 둠
WORN_GUIDE_PROMPT = (
    "Image 1 is a close-up photo of a woman's hand holding a round silver compact mirror. Press-on nail tips "
    "have been roughly laid on its nails as flat cut-outs by a program, one per finger in the right order and "
    "direction (thumb, index, middle, ring, little finger; the top of each tip at the fingertip): this placement only "
    "tells you WHICH design goes on WHICH nail and which way up. The same tips are shown one by one: {names}. "
    "Re-render every one of these nails so the design looks naturally worn on the hand's OWN fingernail, "
    "not pasted: follow the real nail's outline, free edge, curvature, angle and perspective, match the photo's soft "
    "lighting, shadows, reflections and gloss, give clean cuticle and side walls, and remove every cut-out edge, "
    "rectangle, halo, seam, whitened or background patch from the tip photos and any leftover old pink polish. Use "
    "the one-by-one tip images only as the source of each design (ignore their whitened backgrounds). Every finger "
    "keeps exactly the design that is on it now, in the same direction - never move, swap, mirror or rotate a design. "
    "Do not change the designs at all: the same colors, translucency, patterns, decorations, charms, characters, "
    "letters, positions along the nail and sizes, the same finish." " Raised 3D parts (bows, charms, rhinestones, "
    "sculpted gel shapes, including clear ones) stay raised with their thickness, highlights and small shadows - "
    "never flatten them into a painted pattern." + CLEAR_PAINT_EN + PARTIAL_COVER_EN + " "
    "Keep the hand, pose, skin, mirror, sweater, background and framing exactly as in image 1. "
    "No text, labels or watermarks. The tip designs are licensed originals: reproduce them exactly, never alter them."
)


GUIDE_STRICT_EN = (
    "Do not change the designs at all: the same colors, translucency, patterns, decorations, charms, characters, "
    "letters, positions along the nail and sizes, the same finish.",
    "The tip designs are licensed originals: reproduce them exactly, never alter them.",
)


GUIDE_NATURAL_EN = (
    " PRIORITY FOR THIS PHOTO: it will be shown small, so the most important thing is that the nails look like a "
    "real, freshly done manicure on this hand - not like stickers or cut-outs. Keep each nail's design recognizable "
    "(the same base color, finish, main motifs and where they sit along the nail), but tiny details may be softened "
    "or simplified when that makes the nail look more natural. Give every nail a real nail shape that grows from "
    "the cuticle and sits flush on the finger, smooth side walls, natural curvature, a glossy gel surface with "
    "highlights and shading from the photo's light, and a soft contact shadow where it meets the skin. Blend all "
    "edges - no hard cut lines, flat rectangles, floating parts, halos or mismatched lighting."
)


SCENE_OBJ = {"레드와인": ("a glass of red wine", "wine"), "스파클링": ("a flute of sparkling wine", "sparkling wine"),
             "머그": ("a cup of coffee latte", "coffee/latte"), "위스키": ("a glass of whisky", "whisky"),
             "칵테일": ("a cocktail glass", "cocktail"), "향수": ("a perfume bottle", "perfume liquid (and the glass bottle tint)")}


# 팁 방향 규칙 (고정): 팁 하나에서 긴 쪽 = 손톱의 위아래(길이) 축, 그 긴 축의 위쪽 끝 = 손톱 바깥쪽(끝, free edge)
TIP_ORIENT_EN = (
    "Orientation rule for every tip: the tips stand upright in the photo - the TOP end of each tip (nearer the top of "
    "the image) is its FREE EDGE (toward the fingertip, the way the finger extends) and its BOTTOM end is the "
    "cuticle/base, whatever their widths. Never turn a tip upside down."
)


# 잘라 보낸 팁 사진을 손톱에 옮기는 규칙: 팁 사진은 프로그램이 이미 세워 둠 (긴 쪽 = 세로, 세트 사진의 위쪽 끝 = 위)
#   디자인은 그대로 옮기기만 - 다시 그리기 · 색 바꾸기 · 단순화 · 추가 금지
TIP_TRANSFER_EN = (
    "THE TIP IMAGES ARE THE EXACT DESIGNS - TRANSFER THEM, DO NOT REDESIGN THEM. Every tip image has already been "
    "turned upright by the program: its LONG side runs along the nail's length (fingertip <-> cuticle), its TOP "
    "end (the end that was at the top of the customer's set photo) is the FREE EDGE at the fingertip and its "
    "BOTTOM end is the CUTICLE - whichever end is wider. "
    "Lay each tip image onto its nail like a press-on nail: the tip's long axis along the nail's length, its top at "
    "the fingertip and its bottom at the cuticle - never upside down, sideways or mirrored. Only fit it to the nail: "
    "scale it to the nail size, follow the nail's angle, perspective and curvature, and match the photo's lighting "
    "and gloss. Everything else stays exactly as in the tip image: the same colors and translucency (no recoloring, "
    "no color shift toward the drink or background), the same pattern, the same decorations (3D charms, bows, "
    "beads, stickers, dots, stars, lines) at the same positions along the nail and in the same sizes and "
    "proportions, the same finish, and the same clear parts. Do not add, remove, simplify, restyle, blend or "
    "reinterpret anything, and never move a detail to another place on the nail or to another nail. Ignore only "
    "the background around each tip (and any parts of neighbouring tips at the edges of a tip image)."
)


ORIENT_RELATIVE_EN = (
    " ANGLE RELATIVE TO THE NAIL: a character or motif may already be drawn sideways, tilted or upside down ON THE TIP "
    "ITSELF (e.g. a face whose eyes run along the nail, charms along one side edge). Judge every motif by its position "
    "and angle relative to the nail in the tip image - not by whether it looks upright to the viewer - and keep that "
    "relation exactly: the parts near the tip image's free edge stay near the free edge, the parts along its left / "
    "right side stay along the same side, and its tilt to the nail's long axis stays the same."
)


ORIENT_LAID_EN = (
    " Image 1 already shows every design turned this way on its nail: match the motif angles and positions laid in "
    "image 1 and never rotate, straighten or re-arrange a motif (or move its eyes, ears, charms or dots) beyond that, "
    "even when the original photo shows the tip upright."
)
