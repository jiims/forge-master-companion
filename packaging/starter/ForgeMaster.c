/* ForgeMaster.exe: does what ForgeMaster.bat does. It opens the app with the Python in the folder
   beside it, passes on what it was called with, and ends. */
#include <windows.h>
#include <wchar.h>

#define ROOM 32768 /* the longest path and command line that Windows has */

static wchar_t folder[ROOM], file[ROOM], command[ROOM], text[1024];

static int fail(const wchar_t *what)
{
    MessageBoxW(NULL, what, L"Forge Master Companion", MB_ICONERROR | MB_SETFOREGROUND);
    return 1;
}

static BOOL is_there(const wchar_t *name)
{
    int length = _snwprintf(file, ROOM, L"%ls\\%ls", folder, name);
    if (length < 0 || length >= ROOM)
        return FALSE;
    DWORD kind = GetFileAttributesW(file);
    return kind != INVALID_FILE_ATTRIBUTES && !(kind & FILE_ATTRIBUTE_DIRECTORY);
}

int WINAPI wWinMain(HINSTANCE self, HINSTANCE before, wchar_t *arguments, int show)
{
    (void)self, (void)before, (void)show;
    DWORD got = GetModuleFileNameW(NULL, folder, ROOM);
    wchar_t *end = got && got < ROOM ? wcsrchr(folder, L'\\') : NULL;
    if (end)
        *end = 0;
    if (!end || !is_there(L"forge_master\\__main__.py") || !is_there(L"python\\pythonw.exe"))
        return fail(L"ForgeMaster cannot find its files next to this program.\n\n"
                    L"If you opened it from inside the zip: right-click the zip, choose \"Extract All...\", "
                    L"then start ForgeMaster.exe from the extracted folder.\n\n"
                    L"If you moved it out of its folder: put it back, and make a shortcut to it instead.");

    /* file is pythonw.exe now */
    int length = _snwprintf(command, ROOM, L"\"%ls\" -m forge_master %ls", file, arguments);
    if (length < 0 || length >= ROOM)
        return fail(L"ForgeMaster was called with too much text.");
    STARTUPINFOW start = {.cb = sizeof start};
    PROCESS_INFORMATION started;
    if (!CreateProcessW(file, command, NULL, NULL, FALSE, 0, NULL, folder, &start, &started)) {
        _snwprintf(text, 1023, L"Windows could not start ForgeMaster (error %lu).\n\n"
                   L"Try ForgeMaster.bat, or \"ForgeMaster (show errors).bat\" to see what is wrong.", GetLastError());
        return fail(text);
    }
    CloseHandle(started.hThread);
    CloseHandle(started.hProcess);
    return 0;
}
