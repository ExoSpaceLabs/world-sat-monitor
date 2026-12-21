# Analysis workspace: AN-02

AN-02 extends the AN-01 persistent globe workspace (issue #50) without introducing a second renderer or a contact prediction service.

- The shared simulation clock is the source of UTC for Globe and Analysis, Earth rotation and timestamped position/track requests. Pausing captures a frozen UTC. Resume continues from that UTC using the configured simulation speed; Current UTC re-anchors to wall time at that speed.
- The Analysis slider selects whole-minute offsets within a 1, 6 (default), or 24-hour window. Previous/next shift both window and actual simulation cursor by the selected duration, preserving their relative offset. Seek window center selects its midpoint. Center window on cursor only recenters the interval, without changing selected UTC. Selecting a time pauses the simulation. The time window is independent of the actual orbital data coverage.
- Cursor jumps invalidate old positions, tracks and contact geometry; requests are debounced and superseded responses are ignored. A paused snapshot must match the requested timestamp. Missing positions are unavailable, not zero contacts. Group coverage reports ready versus total positions. Synthetic fixture states are labeled in Single mode.
- Resize the miniature by dragging the right or bottom edge (keyboard arrow keys also work). Size and collapse state are retained during route changes. Logical camera dimensions remain unchanged, while the WebGL framebuffer is sized to visible physical pixels to avoid sub-pixel line loss. Resizing defers pixel backing allocation until the edge settles. The same renderer, camera framing, selection and clock remain active, not a second map or a reset zoom. These in-session controls are not browser persistence settings.
- Contact intervals and statistics remain explicitly unavailable pending AN-03.

Regression coverage: frontend analysis-time unit tests, UI-022 (single-satellite cursor, pause/resume, unavailable snapshot, retained canvas, miniature size/collapse), and UI-008 (group batch cursor). Native visual validation remains a separate qualification gate.
