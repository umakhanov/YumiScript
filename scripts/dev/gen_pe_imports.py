"""gen_pe_imports.py: writes the import list into pe_link.yus (IMPORTS) and the matching constants into winrt.yus, between marker lines"""
import os
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "selfhost", "native", "targets", "pe", "")
D = [("KERNEL32.dll", """ExitProcess GetStdHandle WriteFile ReadFile GetFileType GetConsoleMode WriteConsoleW ReadConsoleW GetLastError
 VirtualAlloc VirtualFree VirtualQuery VirtualProtect GetCommandLineW GetEnvironmentStringsW MultiByteToWideChar WideCharToMultiByte
 CreateFileW CloseHandle GetFullPathNameW GetFileAttributesW SetFileAttributesW GetFileInformationByHandle GetFileInformationByHandleEx SetEndOfFile
 DeleteFileW MoveFileExW CreateDirectoryW RemoveDirectoryW GetCurrentDirectoryW SetCurrentDirectoryW FindFirstFileExW FindNextFileW FindClose
 GetModuleFileNameW GetFinalPathNameByHandleW GetSystemTimePreciseAsFileTime QueryPerformanceCounter QueryPerformanceFrequency GetProcessTimes Sleep
 GetCurrentProcess GetCurrentProcessId CreatePipe PeekNamedPipe SetNamedPipeHandleState DuplicateHandle CreateProcessW ResumeThread TerminateProcess
 WaitForSingleObject GetExitCodeProcess CreateJobObjectW AssignProcessToJobObject TerminateJobObject SetInformationJobObject
 CreateTimerQueueTimer DeleteTimerQueueTimer""".split()),
     ("ADVAPI32.dll", ["SystemFunction036"]),
     ("WS2_32.dll", "WSAStartup WSAGetLastError WSASocketW WSAPoll closesocket connect bind listen accept send recv shutdown getsockname getpeername setsockopt getsockopt ioctlsocket".split())]


def put(path, text):
    s = open(path).read()
    a, b = "// <imports>\n", "// </imports>\n"
    i, j = s.index(a) + len(a), s.index(b)
    open(path, "w").write(s[:i] + text + s[j:])


rows = ",\n    ".join('["%s", [%s]]' % (d, ", ".join('"%s"' % f for f in fs)) for d, fs in D)
put(R + "pe_link.yus", "let IMPORTS = [\n    %s\n]\n" % rows)
out, k = [], 100
for d, fs in D:
    for f in fs:
        out.append("let W_%s = -%d\n" % (f, k)); k += 1
for f in "CreateFileW WideCharToMultiByte DuplicateHandle CreateProcessW CreateTimerQueueTimer".split(): out.append("let A_%s = W_%s - 1000\n" % (f, f))
put(R + "winrt.yus", "".join(out))
print(k - 100, "imports")
