# SwiftUI macros require the full Xcode SDK on hosts whose standalone CLT lacks them.
if [[ "${DEVELOPER_DIR:-$(xcode-select -p)}" == "/Library/Developer/CommandLineTools" &&
      -d /Applications/Xcode.app/Contents/Developer ]]; then
  export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
fi
swift=(xcrun swiftc -parse-as-library -swift-version 6 -warnings-as-errors -target "$(uname -m)-apple-macos14.0")
sources=(Sources/{Activity,Components,Evidence,Supervisor,SupervisorPanel,Recovery,RecoveryPanel,Monitoring,MonitorPanel,ReviewPanel,SnapshotFile,FeedClient,ConsoleModel,ConnectionSheet,Dashboard,Detail,Overview,Theme}.swift)
sample=../../../tests/fixtures/release_activity/recorded.json
