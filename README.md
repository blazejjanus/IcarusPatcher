# Icarus startup patch

## Issue

The previous Icarus build repeatedly entered NVIDIA NGX/DLSS feature
initialization (`NVSDK_NGX_D3D11_GetFeatureRequirements`). That recursive
initialization led to a hang or heap corruption on this PC. A related
startup crash was observed when the Steam overlay intercepted the Streamline
exception/dump path. The workaround is a narrowly scoped change in the
game's shipping executable that routes the recursive NGX path to its existing
fallback.

An Icarus update replaced the modified executable, so the workaround was
lost. The new executable has the same verified code sequence at file offset
`0x42C6B82`; the prior workaround changes its conditional branch bytes from
`75 07` to `EB 00`, routing execution to the existing NGX fallback path.

## Apply

1. Close Icarus.
2. In Steam, right-click Icarus in your Library and choose **Properties →
   Installed Files → Browse**. This opens the main Icarus installation folder.
3. Pass that folder to `--game-dir`. The patcher appends the game's executable
   subpath (`Icarus\Binaries\Win64\Icarus-Win64-Shipping.exe`). For example:

   ```powershell
   $gameDir = "D:\Games\steam\steamapps\common\Icarus"
   python .\icarus_patcher.py status --game-dir $gameDir
   python .\icarus_patcher.py apply --game-dir $gameDir
   python .\icarus_patcher.py status --game-dir $gameDir
   ```

The patcher verifies the unique surrounding byte signature, requires the
known file offset, makes and SHA-256-verifies a full backup under `backups\`,
then writes only the two branch bytes and verifies the result. It refuses
unknown or already-modified builds. Run it elevated if Windows denies writes
to the Steam install directory.

The script requires Python 3.9 or newer. It does not contact a server or
upload the executable.

The game was updated again before this patch was reapplied, so Steam may
overwrite it during a future update or file-integrity check. In that case,
rerun `status` and then `apply`; do not force a patch if signature validation
fails.

## Restore

Close Icarus, then run:

```powershell
$gameDir = "D:\Games\steam\steamapps\common\Icarus"
python .\icarus_patcher.py restore --game-dir $gameDir
```

Restore uses the newest verified patcher backup. To select a specific one:

```powershell
$gameDir = "D:\Games\steam\steamapps\common\Icarus"
python .\icarus_patcher.py restore --game-dir $gameDir --backup ".\backups\Icarus-Win64-Shipping.exe.original-<timestamp>-<hash>.exe"
```

Before restoring, the patcher verifies that replacing the current two-byte
patch with the original bytes produces a file whose SHA-256 exactly matches
the selected backup. Restore replaces the complete executable with that
matching backup. Steam's
**Properties → Installed Files → Verify integrity** is an alternative way
to restore the official game files.

## Scope and verification

The change is confined to `Icarus-Win64-Shipping.exe`; it does not modify
Steam-wide overlay settings, configuration files, plugin DLLs, or other
games. The updated build (`Icarus-3.1.2.161811-Shipping-Ursa`) was launched
through Steam after patching and became responsive. The Steam overlay and
Streamline DLLs were present in the process during this successful run, even
though Steam's per-game overlay setting was `0`; the patch therefore worked
without relying on the overlay DLL being absent. Initial loading took about
90 seconds before Windows reported the window as responsive.

For GitHub, publish only the script and documentation. Do not publish the
`backups\` directory or any game executable; `.gitignore` excludes them.
