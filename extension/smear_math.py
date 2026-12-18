# SPDX-License-Identifier: GPL-3.0-or-later
"""Smear Lab's Blender-independent geometry kernel.

Inputs are corresponding, indexed 3D positions in a common coordinate system
(usually world space), NOT just the positions of object origins. All output is
new data. A pose pair gives displacements/chords, not the intervening motion
path. No animation, mesh data, or input iterable is modified.
"""
from math import fsum, hypot, isfinite


def _points(values, name):
    """Read exactly three finite reals per vertex, including mathutils.Vector."""
    try:
        iterator = iter(values)
    except TypeError as exc:
        raise ValueError(f"{name} must contain 3D mesh vertices.") from exc
    output = []
    for i, value in enumerate(iterator):
        try:
            if isinstance(value, (str, bytes)):
                raise ValueError
            x, y, z = value
            point = float(x), float(y), float(z)
            if not all(map(isfinite, point)):
                raise ValueError
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{name} vertex {i} needs three finite coordinates.") from exc
        output.append(point)
    if not output:
        raise ValueError(f"{name} has no mesh vertices.")
    return output


def _sub(p, q):
    return p[0] - q[0], p[1] - q[1], p[2] - q[2]


def _dot(p, q):
    return p[0]*q[0] + p[1]*q[1] + p[2]*q[2]


def _unit(v, norm):
    return v[0]/norm, v[1]/norm, v[2]/norm


def _mean(vectors):
    n = len(vectors)
    return tuple(fsum(v[k] for v in vectors) / n for k in range(3))


def _extent(vertices):
    # Three axis spans (rather than absolute position) keep the noise threshold
    # invariant under moving a character far from the scene origin.
    return max(max(v[k] for v in vertices) - min(v[k] for v in vertices) for k in range(3))


def _samples(start_points, end_points):
    start = _points(start_points, "Pose A")
    end = _points(end_points, "Pose B")
    if len(start) != len(end):
        raise ValueError("Pose A and Pose B must have the same vertex count and order.")
    motion = [_sub(b, a) for a, b in zip(start, end)]
    lengths = [hypot(*v) for v in motion]
    scale = max(_extent(start), _extent(end), max(lengths))
    # bpy mesh coordinates are single-precision, but accepting a large Python
    # number must not leak NaNs/infinities into topology or keyed visibility.
    if not isfinite(scale) or scale > 1e150:
        raise ValueError("Pose coordinates are too far apart to measure safely.")
    return start, end, motion, lengths, scale * 1e-7


def has_motion(start_points, end_points):
    """Whether corresponding vertices move beyond pose-relative numeric noise.

    Pure object motion is detected if the caller supplies *world-space* data.
    Empty, non-finite, or unequal-length poses raise ValueError.
    """
    _, _, _, lengths, tolerance = _samples(start_points, end_points)
    return max(lengths) > tolerance


def _project(positions, axis):
    return [_dot(v, axis) for v in positions]


def _trailing_coordinates(positions, axis):
    """Front-to-back fractions, span, and whether this is a true axial span."""
    scores = _project(positions, axis)
    low, high = min(scores), max(scores)
    width = high - low
    # A card advancing along its normal has no depth silhouette. Give it a
    # consistent in-plane taper instead of moving the entire card rigidly.
    # Work in the object's own shape axes, so rotating the input rotates output.
    axial = width > _extent(positions) * 1e-7
    if not axial:
        first = max(positions, key=lambda p: hypot(*p))
        opposite = max(positions, key=lambda p: hypot(*_sub(p, first)))
        chord = _sub(first, opposite)
        length = hypot(*chord)
        if length == 0.0:  # A single vertex / fully coincident anchor.
            return [1.0] * len(positions), 0.0, False
        scores = _project(positions, _unit(chord, length))
        low, high = min(scores), max(scores)
        width = high - low
    if width == 0.0:
        return [1.0] * len(positions), 0.0, False
    return [max(0.0, min(1.0, (high - s)/width)) for s in scores], width, axial


def _pins(values, count):
    """An omitted group is free; a malformed mask cannot silently damage a pose."""
    if values is None:
        return None
    message = "Pin weights must contain one finite number from 0 to 1 per vertex."
    try:
        if isinstance(values, (str, bytes)):
            raise ValueError
        weights = []
        for value in values:
            if isinstance(value, (str, bytes)):
                raise ValueError
            weight = float(value)
            if not 0.0 <= weight <= 1.0 or len(weights) >= count:
                raise ValueError
            weights.append(weight)
        if len(weights) != count:
            raise ValueError
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(message) from exc
    return weights


def _section_lines(positions, axis, fractions):
    """Estimate a bent centerline, not a single global attractor.

    Scatter perpendicular coordinates into nine overlapping longitudinal slices.
    This is O(n) with fixed additional slice storage; there is no vertex-neighbor
    search. A tall tail, for example, narrows around its own height rather than
    being dragged toward the middle of the torso. All axes are object-relative.
    """
    last = 8
    bins = [[0.0] * 4 for _ in range(last + 1)]
    for v, fraction in zip(positions, fractions):
        u = fraction * last
        left = min(int(u), last - 1)
        mix = u - left
        along = _dot(v, axis)
        cross = [v[k] - along * axis[k] for k in range(3)]
        for index, share in ((left, 1.0 - mix), (left + 1, mix)):
            if share:
                acc = bins[index]
                for k in range(3):
                    acc[k] += share * cross[k]
                acc[3] += share
    centers = [tuple(s[k] / s[3] for k in range(3)) if s[3] else None for s in bins]
    # The tail and nose bins always contain at least one sample. A sparse shape
    # may have only those endpoints; interpolate any missing slices once here.
    populated = [i for i, c in enumerate(centers) if c is not None]
    for lo, hi in zip(populated, populated[1:]):
        for i in range(lo + 1, hi):
            t = (i - lo) / (hi - lo)
            centers[i] = tuple((1-t)*centers[lo][k] + t*centers[hi][k] for k in range(3))
    return centers


def _cross_offset(point, axis, fraction, centers):
    """Offset from the local axis line; has zero component in the travel axis."""
    last = len(centers) - 1
    u = fraction * last
    left = min(int(u), last - 1)
    mix = u - left
    along = _dot(point, axis)
    c0, c1 = centers[left], centers[left + 1]
    return tuple(point[k] - along*axis[k] - ((1-mix)*c0[k] + mix*c1[k]) for k in range(3))


def smear_vertices(start_points, end_points, amount=1.0, *, anchor_points=None,
                   profile="CLASSIC", pin_weights=None):
    """Return a list of new smeared (x, y, z) vertex tuples.

    `anchor_points` is the evaluated shape at the frame where the smear will
    appear (defaults to the end pose). Strength is clamped to [0, 2]. The
    CLASSIC profile keeps the v1 backward-chord algorithm and numeric output.
    TAPERED protects the leading 35% of the silhouette, smoothly limits tail
    length relative to the anchor's span, and narrows the trailing cross
    section around its own path on coherent motion. A flat card traveling
    normal to its face uses an in-plane falloff without cross-section squeeze.
    Points without measurable extent are unsmeared in TAPERED.

    Optional pin_weights follow vertex order: 0 = free, 1 = exactly at anchor;
    intermediate weights linearly blend that vertex only, in either profile.
    Pins and the stationary leading zone do not rely on float tolerances.

    Stable vertex correspondence must be checked by the caller: identical
    counts cannot tell us a mesh was re-indexed. Empty, unmeasurable or
    non-finite data raises ValueError. No Blender or third-party imports.
    """
    try:
        amount = float(amount)
        if not isfinite(amount):
            raise ValueError
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Smear strength must be a finite number.") from exc
    amount = max(0.0, min(2.0, amount))
    start, end, motion, lengths, tolerance = _samples(start_points, end_points)
    anchor = end if anchor_points is None else _points(anchor_points, "Smear frame")
    if len(anchor) != len(start):
        raise ValueError("The smear frame must have the same vertex count and order as the two poses.")
    if profile not in ("CLASSIC", "TAPERED"):
        raise ValueError("Smear profile must be CLASSIC or TAPERED.")
    pins = _pins(pin_weights, len(anchor))
    strongest = max(range(len(lengths)), key=lengths.__getitem__)
    if not amount or lengths[strongest] <= tolerance:
        return list(anchor)

    # Relative origin keeps projections/centers stable in offset scenes.
    local = [_sub(p, anchor[0]) for p in anchor]
    if max(hypot(*v) for v in local) > 1e150:
        raise ValueError("Smear-frame vertices are too far apart to measure safely.")

    mean_motion = _mean(motion)
    center_speed = hypot(*mean_motion)
    mean_speed = fsum(lengths)/len(lengths)
    coherent = center_speed > 0.15 * mean_speed
    # On a turn in place or limbs moving in opposite directions, there is no
    # reliable centroid travel. The fastest indexed vertex supplies a stable
    # silhouette direction; individual vertices *still* follow their own chords.
    axis = (_unit(mean_motion, center_speed) if coherent
            else _unit(motion[strongest], lengths[strongest]))
    fractions, span, axial = _trailing_coordinates(local, axis)
    tapered = profile == "TAPERED"
    if tapered:
        if span == 0.0:
            return list(anchor)
        # The nose is held *exactly* still. A quadratic onset avoids a seam
        # and keeps the bulk of the pose readable. Unlike a generic smoothstep,
        # the tail still gains length all the way to its tip.
        zone = 0.35
        x = [max(0.0, (t - zone) / (1.0 - zone)) for t in fractions]
        ramp = [t*t*(2.0-t) for t in x]
        cap = (0.56 + 0.18*amount)*span
        centers = _section_lines(local, axis, fractions) if coherent and axial else None
    else:
        ramp = [t*t*(3.0 - 2.0*t) for t in fractions]

    if not coherent:
        local_center = _mean(local)
        # These centers, like all projections above, are measured relative to a
        # vertex rather than averaged in a distant world-space coordinate system.
        local_a = [_sub(p, start[0]) for p in start]
        local_b = [_sub(p, end[0]) for p in end]
        center_a, center_b = _mean(local_a), _mean(local_b)

    result = []
    for i, (point, delta, length, weight) in enumerate(zip(anchor, motion, lengths, ramp)):
        factor = amount * weight
        pin = 0.0 if pins is None else pins[i]
        if not factor or pin == 1.0 or length <= tolerance:
            result.append(point)
            continue
        if tapered:
            # Soft saturation. Slow moves remain approximately linear; even a
            # teleport-sized sample can never drag a multi-body-length ribbon.
            factor *= cap / hypot(cap, amount*length)
        if not coherent:
            a_rad, b_rad = _sub(local_a[i], center_a), _sub(local_b[i], center_b)
            # Two endpoints cannot determine how a near-half-turn traveled.
            # Do not drag a tip through the body center because the straight
            # chord happens to pass through it. Preserve a quarter of its axial
            # radius while never introducing motion on an originally still axis.
            if _dot(a_rad, b_rad) < 0.0:
                radius = _sub(local[i], local_center)
                inward = _dot(radius, delta)
                if inward > 0.0:
                    factor = min(factor, 0.75 * (_dot(radius, radius) / inward))
        factor *= (1.0 - pin)
        dx, dy, dz = factor*delta[0], factor*delta[1], factor*delta[2]
        if tapered and centers is not None:
            # Motion-driven pinch, not a fixed scale: tiny moves stay tiny.
            # A transverse radius always retains >=54% before pinning, and
            # a stationary or leading detail is never touched.
            squeeze = 0.46 * (factor*length / cap)
            cross = _cross_offset(local[i], axis, fractions[i], centers)
            dx, dy, dz = dx + squeeze*cross[0], dy + squeeze*cross[1], dz + squeeze*cross[2]
        v = (point[0] - dx, point[1] - dy, point[2] - dz)
        if not all(map(isfinite, v)):
            raise ValueError("Smear coordinates exceed the supported numeric range.")
        result.append(v)
    return result
