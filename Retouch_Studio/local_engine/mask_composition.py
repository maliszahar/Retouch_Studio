"""Retouch Studio 2.0.29: conservative BiRefNet contour recovery, NOT new inference.

SAM determines ownership. BiRefNet supplies the alpha value of every exported
pixel. Repair ONLY short, connected, unassigned outer fringes away from other
people. Never fill an entire foreground component by nearest-person guessing.
No RGB/photo files, learned refinement, score-based tie breaking or downloads.
"""
import cv2
import numpy as np
from perf_trace import span, emit


WORK_SIDE = 2048


def recover_outer_fringe(general, masks):
    """Return per-person alpha masks + a numeric audit; never mutate inputs.

    Distances/eligibility use a bounded analysis grid. Full-resolution SAM
    ownership is retained exactly, including conflicts for manual review. A
    proposed addition must touch that person's seed THROUGH eligible foreground,
    never cross background or another owner's seed. Missing internal contact
    pixels, ties, remote gaps, unseeded islands and single detections stay unknown.
    This deliberately does NOT guarantee a complete union or anatomical accuracy.
    """
    if general.ndim != 2 or general.dtype != np.uint8:
        raise ValueError('Потрібна 8-бітна загальна маска BiRefNet.')
    height, width = general.shape
    if not height or not width or len(masks) > 4:
        raise ValueError('Некоректні розміри/кількість масок композиції.')
    count = np.zeros(general.shape, np.uint8)
    result = []
    for mask in masks:
        if mask.shape != general.shape:
            raise ValueError('Розміри масок композиції не збігаються.')
        if mask.dtype != np.bool_:
            raise ValueError('Композиція очікує бінарні маски SAM.')
        owned = mask & (general > 0)
        count += owned
        result.append(np.where(owned, general, 0).astype(np.uint8))
    audit = {'restored_pixels': 0, 'analysis_side': 0, 'radius': 0}
    # One detection does not establish that only one person was in the photo.
    if sum(bool(mask.any()) for mask in result) < 2 or not np.any((general > 0) & (count == 0)):
        return result, audit

    with span('composition.outer_fringe', width=width, height=height):
        scale = min(1., WORK_SIDE / max(height, width))
        size = (max(1, round(width*scale)), max(1, round(height*scale)))
        # Require a majority for each SAM seed on the analysis grid. Thin details
        # are not lost from the final masks: originals above are never resampled.
        support = cv2.resize((general > 0).astype(np.float32), size, interpolation=cv2.INTER_AREA) > 0
        seeds = [cv2.resize((mask > 0).astype(np.float32), size, interpolation=cv2.INTER_AREA) >= .5
                 for mask in result]
        active = [i for i, seed in enumerate(seeds) if seed.any()]
        if len(active) < 2:
            return result, audit
        seed_count = np.zeros(support.shape, np.uint8)
        for seed in seeds:
            seed_count += seed
        missing = support & (seed_count == 0)
        radius = max(2, min(32, round(max(size)*.012)))
        # Explicit padding also works for foreground touching the photo edge.
        boundary_distance = cv2.distanceTransform(np.pad(support.astype(np.uint8), 1), cv2.DIST_L2, 5)[1:-1, 1:-1]
        outer = boundary_distance <= radius
        distances = [cv2.distanceTransform((~seeds[i]).astype(np.uint8), cv2.DIST_L2, 5)
                     for i in active]
        additions = np.zeros(support.shape, np.uint8)
        for offset, owner in enumerate(active):
            nearest = distances[offset]
            other = np.minimum.reduce([d for j, d in enumerate(distances) if j != offset])
            # A fixed no-growth zone near OTHER people protects contact/hands.
            eligible = (missing & outer & (nearest <= radius) &
                        (other > 3*radius) & (other-nearest > 2*radius))
            if not eligible.any():
                continue
            # Keep only proposal components actually attached to this person's
            # seed. No leap over white gaps, disconnected missed hands or bodies.
            connected = (eligible | seeds[owner]).astype(np.uint8)
            _, labels = cv2.connectedComponents(connected, connectivity=4)
            attached = np.unique(labels[seeds[owner]])
            attached = attached[attached > 0]
            additions[eligible & np.isin(labels, attached)] = owner+1

        # Re-evaluate at full document size. Never replace existing SAM ownership,
        # even if analysis downsampling overlooked a small finger or another ID.
        assigned = cv2.resize(additions, (width, height), interpolation=cv2.INTER_NEAREST)
        available = (general > 0) & (count == 0)
        for i, mask in enumerate(result):
            extra = available & (assigned == i+1)
            if scale < 1 and extra.any():
                # A narrow white gap can vanish on the analysis grid. Validate
                # connectivity once more at native resolution before accepting.
                _, native_labels = cv2.connectedComponents((extra | (mask > 0)).astype(np.uint8), connectivity=4)
                attached = np.unique(native_labels[mask > 0])
                extra &= np.isin(native_labels, attached[attached > 0])
                del native_labels
            mask[extra] = general[extra]
            audit['restored_pixels'] += int(extra.sum())
        audit.update(analysis_side=max(size), radius=radius)
        emit('composition.restored_pixels', 0, count=audit['restored_pixels'])
    return result, audit
