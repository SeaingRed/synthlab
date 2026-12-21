"""Run python -m tools.build_genres to regenerate the expansion."""

import json
from dataclasses import replace

import numpy as np

from synthlab.studio import library as lib

# pack, palette, drive, movement Hz, emphasis
PACKS = """
Neurofunk wavetable,fm,saw 2.8 4 bass
Riddim fm4,square,fm 3 2 bass
Tearout fm4,saw,noise 3.5 8 fx
Colour-Bass wavetable,pluck,fm4 1.6 3 pluck
Liquid-DnB sine,triangle,fm4 1.1 0.5 keys
Psytrance saw,fm,pluck 2 6 pluck
Forest-Psy noise,pluck,wavetable 1.7 9 fx
Hard-Techno square,saw,fm4 3 5 bass
Schranz noise,square,fm 3.5 10 fx
Rawstyle supersaw,fm4,saw 3.2 4 lead
Frenchcore sine,square,supersaw 3.5 6 bass
Hyperpop supersaw,triangle,wavetable 1.8 7 lead
IDM pluck,noise,fm4 2 11 fx
UK-Garage sine,square,fm4 1.4 2 keys
Bass-House fm,saw,square 2.4 4 bass
Acid saw,square,saw 2.6 6 pluck
Melodic-Techno pluck,saw,wavetable 1.5 2 lead
Synthwave supersaw,square,triangle 1.3 0.8 pad
Cinematic noise,fm4,supersaw 1.7 0.4 pad
Ambient wavetable,sine,pluck 1 0.15 pad
"""
WORDS = "Orbit Flare Prism Tide Echo Coil Static Drift Pulse Halo".split()


def build():
    rng = np.random.default_rng(611)
    defaults = lib.Patch().to_json()
    result = []
    vectors = []
    for line in PACKS.strip().splitlines():
        genre, palette, drive, rate, focus = line.split()
        for i, family in enumerate(list(lib.FAMILIES) * 4 + [focus] * 6):
            name = f"{genre} {WORDS[i // 6 if i < 24 else i - 20]} {family.title()}"
            for _ in range(320):
                p = lib.draw_patch(family, rng)
                p = replace(
                    p,
                    name=name,
                    osc1=str(rng.choice(palette.split(","))),
                    drive=float(rng.uniform(1, float(drive))),
                    mod1_src="lfo",
                    mod1_dst="cutoff",
                    mod1_amt=float(rng.uniform(0.12, 0.72)),
                    mod_lfo_rate=float(rate) * float(rng.choice([0.5, 1, 1.5])),
                    resonance=0.82 if genre == "Acid" else p.resonance,
                )
                check = lib.Synth(p).note(lib.FAMILIES[family]["pitch"], 1.1)
                rms = np.sqrt(np.mean(check**2))
                if not 0.035 < rms < 0.46 or abs(check).max() >= 0.98:
                    continue
                rendered = lib._render(p, lib.FAMILIES[family]["pitch"])
                if rendered is None:
                    continue
                audio, features = rendered
                v = features.vector()
                if (
                    vectors
                    and np.min(np.linalg.norm(np.array(vectors) - v, axis=1)) < lib._SEP
                ):
                    continue
                vectors.append(v)
                result.append(
                    dict(
                        name=name,
                        family=family,
                        tags=[family, genre.lower(), *lib.derive_tags(features)],
                        centroid=round(features.centroid),
                        spectrum=lib.band_magnitudes(audio),
                        patch={
                            k: val
                            for k, val in p.to_json().items()
                            if defaults.get(k) != val
                        },
                    )
                )
                break
            else:
                raise ValueError(name)
    lib.LIBRARY_PATH.with_name("genres.json").write_text(
        json.dumps(result, separators=(",", ":")), encoding="utf8"
    )


if __name__ == "__main__":
    build()
