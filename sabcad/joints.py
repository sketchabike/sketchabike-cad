# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The joint table (PRD 6.3): which end of which tube is mitered into which receiver. The 3D
model cuts its tubes by it (sabcad_3d.solids) and the cut list reads its miters from it
(sabcad.cutlist). Pure data: no engine."""

# Mitered tube -> ((node at the joint, receiver), ...). The "stay receiver" is the layout's
# receiving tube (Layout.receiving_tube): the seat tube on a diamond, the top tube on a
# Hellenic. The BB shell is a receiver along y through the BB node.
MITERS = {
    "seat_tube": (("bb", "bb_shell"),),
    "down_tube": (("bb", "bb_shell"), ("dt_ht", "head_tube")),
    "top_tube": (("st_tt", "seat_tube"), ("tt_ht", "head_tube")),
    "chainstay_l": (("cs_bb_l", "bb_shell"),),
    "chainstay_r": (("cs_bb_r", "bb_shell"),),
    "seat_stay_l": (("ss_top_l", "stay receiver"),),
    "seat_stay_r": (("ss_top_r", "stay receiver"),),
}
