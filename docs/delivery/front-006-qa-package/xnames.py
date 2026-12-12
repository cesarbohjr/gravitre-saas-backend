import ctypes, ctypes.util
x = ctypes.cdll.LoadLibrary(ctypes.util.find_library("X11"))
x.XOpenDisplay.restype = ctypes.c_void_p
d = x.XOpenDisplay(None); root = x.XDefaultRootWindow(ctypes.c_void_p(d))
def walk(w, depth=0):
    r = ctypes.c_ulong(); p = ctypes.c_ulong(); ch = ctypes.POINTER(ctypes.c_ulong)(); n = ctypes.c_uint()
    x.XQueryTree(ctypes.c_void_p(d), ctypes.c_ulong(w), ctypes.byref(r), ctypes.byref(p), ctypes.byref(ch), ctypes.byref(n))
    for i in range(n.value):
        nm = ctypes.c_char_p(); x.XFetchName(ctypes.c_void_p(d), ctypes.c_ulong(ch[i]), ctypes.byref(nm))
        if nm.value: print(nm.value.decode())
        if depth < 3: walk(ch[i], depth + 1)
walk(root)
