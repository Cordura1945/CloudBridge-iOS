# CloudBridge – notes for Claude

- Backend tests (run here): `cd backend && python3 -W ignore -m unittest discover -s tests`
- iOS build on the phone: Henge `build` with project `CloudBridge-iOS` (henge-project.json). CI alternative: `.github/workflows/ios.yml` (XcodeGen + xcodebuild, unsigned IPA artifact).
- Icon: `python3 tools/make_icon.py ios/Resources/AppIcon.png`, then copy into `ios/Resources/Assets.xcassets/AppIcon.appiconset/`.
- Keep `ios/Core/ServerSetup.swift` template in sync with `deploy/cloud-init.yaml`.
- Safety invariants (never relax): no deleting icloudpd flags, no overwrite at destination, no secrets in logs/repo.
- Status and open questions: HANDOVER.md.
