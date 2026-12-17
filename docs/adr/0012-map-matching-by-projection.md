# Map-match by projecting onto the route shape within a forward window

Each reading is projected onto the GTFS shape of its route direction (linear referencing), giving its distance along the route; the search is limited to a window ahead of the same vehicle's previous position so loops and streets used in both directions do not snap to the wrong part of the shape. Readings farther than a threshold from the shape are quarantined as off route. Probabilistic map matching (HMM, Valhalla) was rejected for V1 as far more machinery than a fixed, known shape per reading needs.
