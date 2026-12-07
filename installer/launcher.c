/* CNJobAgent.exe: the program the Start-menu and desktop shortcuts open.
 *
 * Starts runtime\pythonw.exe -m cn_job_agent.desktop from the folder this exe is in, with the
 * bundled Python and PostgreSQL on PATH, and returns. The desktop module shows the start-up
 * window, starts the database and the web server, and opens the app window.
 *
 * Build (Developer Command Prompt): rc /nologo launcher.rc && cl /nologo /O2 /W3 launcher.c launcher.res
 *     /link /SUBSYSTEM:WINDOWS user32.lib /OUT:CNJobAgent.exe
 */
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <stdio.h>
#include <wchar.h>

#define LONG_PATH 4096
#define SEP L"\\"

static void fail(const wchar_t *message)
{
    /* title: 国内求职 Agent */
    MessageBoxW(NULL, message, L"\x56fd\x5185\x6c42\x804c Agent", MB_OK | MB_ICONERROR);
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR args, int show)
{
    static wchar_t dir[LONG_PATH], python[LONG_PATH], path[32768], command[LONG_PATH * 2];
    static wchar_t old_path[30000];
    DWORD n = GetModuleFileNameW(NULL, dir, LONG_PATH);
    wchar_t *slash;
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    (void)instance; (void)previous; (void)show;

    if (n == 0 || n >= LONG_PATH) { fail(L"Cannot locate the program folder."); return 1; }
    slash = wcsrchr(dir, L'\\');
    if (slash) *slash = 0;

    swprintf(python, LONG_PATH, L"%ls" SEP L"runtime" SEP L"pythonw.exe", dir);
    if (GetFileAttributesW(python) == INVALID_FILE_ATTRIBUTES) {
        /* 程序文件不完整，请重新安装。 */
        fail(L"\x7a0b\x5e8f\x6587\x4ef6\x4e0d\x5b8c\x6574\xff0c\x8bf7\x91cd\x65b0\x5b89\x88c5\x3002");
        return 1;
    }

    old_path[0] = 0;
    GetEnvironmentVariableW(L"PATH", old_path, 30000);
    swprintf(path, 32768, L"%ls" SEP L"runtime;%ls" SEP L"runtime" SEP L"Library" SEP L"bin;%ls"
             SEP L"runtime" SEP L"Scripts;%ls", dir, dir, dir, old_path);
    SetEnvironmentVariableW(L"PATH", path);
    SetEnvironmentVariableW(L"PYTHONUTF8", L"1");
    SetEnvironmentVariableW(L"PYTHONNOUSERSITE", L"1");
    SetEnvironmentVariableW(L"PYTHONHOME", NULL);
    SetEnvironmentVariableW(L"PYTHONPATH", NULL);

    swprintf(command, LONG_PATH * 2, L"\"%ls\" -m cn_job_agent.desktop %ls", python, args ? args : L"");
    ZeroMemory(&si, sizeof si);
    si.cb = sizeof si;
    ZeroMemory(&pi, sizeof pi);
    if (!CreateProcessW(python, command, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
        fail(L"\x65e0\x6cd5\x542f\x52a8\x7a0b\x5e8f\x3002");   /* 无法启动程序。 */
        return 1;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
