#!/bin/zsh
# 맥 앱(dist/DocConv.app)을 만든다. 파일 연결 정보(Info.plist)를 넣고 서명을 다시 한다.
set -e
R="$(cd "$(dirname "$0")" && pwd)"; cd "$R"
.venv/bin/pyinstaller --noconfirm --windowed --name DocConv \
  --icon "$R/build_assets/DocConv.icns" --osx-bundle-identifier com.docconv.app \
  --add-data "$R/docconv/data:docconv/data" --add-data "$R/docconv/app/static:docconv/app/static" \
  --collect-submodules webview --collect-data docx --paths "$R" \
  --distpath "$R/dist" --workpath "$R/build" --specpath "$R/build_assets" "$R/app_main.py"
.venv/bin/python - <<'PY'
import plistlib
p = "dist/DocConv.app/Contents/Info.plist"
d = plistlib.load(open(p, "rb"))
d["CFBundleDocumentTypes"] = [
    {"CFBundleTypeName": n, "CFBundleTypeExtensions": [e], "CFBundleTypeRole": "Editor", "LSHandlerRank": "Alternate"}
    for n, e in [("한글 문서", "hwp"), ("한글 문서(HWPX)", "hwpx"), ("Word 문서", "docx"), ("PDF 문서", "pdf")]
]
plistlib.dump(d, open(p, "wb"))
PY
codesign --force --deep -s - dist/DocConv.app   # 설정을 바꿨으니 서명을 다시 한다
rm -rf build
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f dist/DocConv.app
