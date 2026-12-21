"""Write the Windows version resource (publisher, product, version) for PyInstaller."""
import sys

AUTHOR = "Alireza Hosseinzadeh"
NAME = "Jalali Taskbar Clock"

version = sys.argv[1]
numbers = tuple(int(part) for part in version.split(".")) + (0,)

fields = {
    "CompanyName": AUTHOR,
    "FileDescription": NAME,
    "FileVersion": version,
    "InternalName": "JalaliTaskbarClock",
    "LegalCopyright": AUTHOR,
    "OriginalFilename": "JalaliTaskbarClock.exe",
    "ProductName": NAME,
    "ProductVersion": version,
}
strings = ", ".join(f"StringStruct({key!r}, {value!r})" for key, value in fields.items())

with open("version_info.txt", "w", encoding="utf-8") as f:
    f.write(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}),
  kids=[
    StringFileInfo([StringTable('040904B0', [{strings}])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""")
