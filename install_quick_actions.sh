#!/bin/zsh
# Finder 우클릭 > 빠른 동작 에 "DocConv: PDF로 변환 / Word로 변환 / 한글(HWPX)로 변환"을 추가한다.
# 앱을 /Applications 가 아닌 곳에 두었다면 APP=경로 로 알려 준다.
set -e
APP="${APP:-/Applications/DocConv.app}"
[ -d "$APP" ] || { echo "앱을 찾을 수 없습니다: $APP"; exit 1; }
make_one() {  # 이름 형식
  local dir="$HOME/Library/Services/$1.workflow/Contents"
  mkdir -p "$dir"
  /usr/bin/python3 - "$1" "$2" "$APP" "$dir" <<'PY'
import plistlib, sys, uuid
name, fmt, app, d = sys.argv[1:]
script = f'"{app}/Contents/MacOS/DocConv" --convert {fmt} "$@"'
doc = {
  "AMApplicationBuild": "523", "AMApplicationVersion": "2.10",
  "AMDocumentVersion": "2",
  "actions": [{"action": {
      "AMAccepts": {"Container": "List", "Optional": True, "Types": ["com.apple.cocoa.string"]},
      "AMActionVersion": "2.0.3", "AMApplication": ["Automator"], "AMParameterProperties": {
        "COMMAND_STRING": {}, "CheckedForUserDefaultShell": {}, "inputMethod": {}, "shell": {}, "source": {}},
      "AMProvides": {"Container": "List", "Types": ["com.apple.cocoa.string"]},
      "ActionBundlePath": "/System/Library/Automator/Run Shell Script.action",
      "ActionName": "Run Shell Script",
      "ActionParameters": {"COMMAND_STRING": script, "CheckedForUserDefaultShell": True,
                           "inputMethod": 1, "shell": "/bin/zsh", "source": ""},
      "BundleIdentifier": "com.apple.RunShellScript", "CFBundleVersion": "2.0.3",
      "CanShowSelectedItemsWhenRun": False, "CanShowWhenRun": True, "Category": ["AMCategoryUtilities"],
      "Class Name": "RunShellScriptAction", "InputUUID": str(uuid.uuid4()).upper(),
      "Keywords": ["Shell", "Script"], "OutputUUID": str(uuid.uuid4()).upper(),
      "UUID": str(uuid.uuid4()).upper(), "isViewVisible": True,
      "ShowWhenRun": False}}],
  "connectors": {},
  "workflowMetaData": {"serviceInputTypeIdentifier": "com.apple.Automator.fileSystemObject",
                       "serviceOutputTypeIdentifier": "com.apple.Automator.nothing",
                       "serviceApplicationBundleID": "com.apple.finder",
                       "workflowTypeIdentifier": "com.apple.Automator.servicesMenu"},
}
plistlib.dump(doc, open(f"{d}/document.wflow", "wb"))
info = {"CFBundleName": name, "NSServices": [{
  "NSMenuItem": {"default": name}, "NSMessage": "runWorkflowAsService",
  "NSRequiredContext": {"NSApplicationIdentifier": "com.apple.finder"},
  "NSSendFileTypes": ["public.item"]}]}
plistlib.dump(info, open(f"{d}/Info.plist", "wb"))
PY
}
make_one "DocConv: PDF로 변환" pdf
make_one "DocConv: Word로 변환" docx
make_one "DocConv: 한글(HWPX)로 변환" hwpx
/System/Library/CoreServices/pbs -update 2>/dev/null || true
echo "설치했습니다. Finder에서 파일 우클릭 > 빠른 동작 에서 확인하세요."
