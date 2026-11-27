'use strict';

// KWin 6.8's native quick-tile root contains eight edge/corner tiles.
// Custom tile layouts are left untouched.
function applyQuickTilePadding(tile) {
    if (tile === null || tile.parent === null || tile.parent.tiles.length !== 8) {
        return;
    }
    tile.parent.padding = 15;
}

function connectWindow(window) {
    window.tileChanged.connect(applyQuickTilePadding);
    applyQuickTilePadding(window.tile);
}

workspace.windowAdded.connect(connectWindow);
for (const window of workspace.windowList()) {
    connectWindow(window);
}
print('Coop Quick Tile Gaps loaded: 15 px; existing shortcuts retained.');
