"""A stand-in for the Android classes that selfhost/cli/android_code.yus calls, so that its two classes really RUN in a test: enjarify turns classes.dex into Java
bytecode, these stubs are compiled with javac, and Check drives the activity as Android would.  Every call the classes make is written to a log.
This proves the logic and the calls (names, types, order); it does not prove that a real Android accepts the package."""
from pathlib import Path
import subprocess

STUBS = {
    "android/content/Context": "public class Context { public static java.util.List<String> log = new java.util.ArrayList<>(); }",
    "android/content/ContentResolver": """public class ContentResolver { public static java.io.ByteArrayOutputStream file; public static boolean broken;
        public java.io.OutputStream openOutputStream(android.net.Uri u) throws java.io.IOException { if (broken) throw new java.io.FileNotFoundException("full"); Context.log.add("open " + u); return file = new java.io.ByteArrayOutputStream(); } }""",
    "android/content/Intent": """public class Intent { public String text = ""; public android.net.Uri data; public Intent() {} public Intent(String a) { text = a; }
        public Intent addCategory(String c) { text += " " + c; return this; } public Intent setType(String t) { text += " " + t; return this; } public Intent putExtra(String k, String v) { text += " " + k + "=" + v; return this; } public android.net.Uri getData() { return data; } }""",
    "android/net/Uri": "public class Uri { public String s; public Uri(String s) { this.s = s; } public String toString() { return s; } }",
    "android/os/Bundle": "public class Bundle {}",
    "android/os/Build": "public class Build { public static class VERSION { public static int SDK_INT = 24; } }",
    "android/util/Base64": "public class Base64 { public static byte[] decode(String s, int flags) { return java.util.Base64.getDecoder().decode(s); } }",
    "android/view/View": "public class View {}",
    "android/widget/Toast": """public class Toast { String t; public static Toast makeText(android.content.Context c, CharSequence s, int n) { Toast x = new Toast(); x.t = s.toString(); return x; } public void show() { android.content.Context.log.add("toast " + t); } }""",
    "android/app/Activity": """public class Activity extends android.content.Context { public static boolean chooser = true, allowed = false; void say(String s) { log.add(s); }
        protected void onCreate(android.os.Bundle b) { say("super.onCreate"); } public void onBackPressed() { say("super.onBackPressed"); } protected void onActivityResult(int a, int b, android.content.Intent i) { }
        public void setContentView(android.view.View v) { say("setContentView"); } public android.content.ContentResolver getContentResolver() { return new android.content.ContentResolver(); }
        public void startActivityForResult(android.content.Intent i, int n) { if (!chooser) throw new RuntimeException("no activity"); say("start " + n + " " + i.text); }
        public int checkSelfPermission(String p) { return allowed ? 0 : -1; } public void requestPermissions(String[] p, int n) { say("ask " + p[0]); } public android.content.Intent getIntent() { return new android.content.Intent("self"); }
        public Object getSystemService(String n) { say("service " + n); return new NotificationManager(); } }""",
    "android/app/Notification": """public class Notification { String t = ""; public static class Builder { Notification n = new Notification(); public Builder(android.content.Context c) { n.t = "old"; }
        public Builder(android.content.Context c, String ch) { if (android.os.Build.VERSION.SDK_INT < 26) throw new NoSuchMethodError(); n.t = ch; } public Builder setSmallIcon(int i) { n.t += " " + Integer.toHexString(i); return this; }
        public Builder setContentTitle(CharSequence s) { n.t += " [" + s + "]"; return this; } public Builder setContentText(CharSequence s) { n.t += " [" + s + "]"; return this; } public Builder setContentIntent(PendingIntent p) { n.t += " " + p.t; return this; }
        public Builder setAutoCancel(boolean b) { n.t += " " + b; return this; } public Notification build() { return n; } } }""",
    "android/app/NotificationManager": """public class NotificationManager { public void createNotificationChannel(NotificationChannel c) { android.content.Context.log.add("channel " + c.t); } public void notify(int n, Notification x) { android.content.Context.log.add("notify " + n + " " + x.t); } }""",
    "android/app/NotificationChannel": """public class NotificationChannel { String t; public NotificationChannel(String a, CharSequence b, int c) { if (android.os.Build.VERSION.SDK_INT < 26) throw new NoClassDefFoundError(); t = a + " " + c; } }""",
    "android/app/PendingIntent": """public class PendingIntent { String t; public static PendingIntent getActivity(android.content.Context c, int r, android.content.Intent i, int f) { PendingIntent p = new PendingIntent(); p.t = i.text + "/" + Integer.toHexString(f); return p; } }""",
    "android/webkit/ValueCallback": "public interface ValueCallback<T> { void onReceiveValue(T v); }",
    "android/webkit/WebSettings": """public class WebSettings { void say(String s) { android.content.Context.log.add(s); } public void setJavaScriptEnabled(boolean b) { say("js " + b); } public void setDomStorageEnabled(boolean b) { say("storage " + b); } public void setMediaPlaybackRequiresUserGesture(boolean b) { say("gesture " + b); } }""",
    "android/webkit/WebView": """public class WebView extends android.view.View { public static boolean back; public static WebChromeClient client; public WebView(android.content.Context c) {} public WebSettings getSettings() { return new WebSettings(); }
        public void setWebChromeClient(WebChromeClient c) { client = c; } public void loadUrl(String u) { android.content.Context.log.add("load " + u); } public boolean canGoBack() { return back; } public void goBack() { android.content.Context.log.add("goBack"); } }""",
    "android/webkit/JsResult": "public class JsResult {}",
    "android/webkit/JsPromptResult": """public class JsPromptResult extends JsResult { public void confirm(String s) { android.content.Context.log.add("answer " + s); } }""",
    "android/webkit/WebChromeClient": """public class WebChromeClient { public boolean onShowFileChooser(WebView v, ValueCallback<android.net.Uri[]> c, FileChooserParams p) { return false; } public boolean onJsPrompt(WebView v, String u, String m, String d, JsPromptResult r) { return false; }
        public static class FileChooserParams { public android.content.Intent createIntent() { return new android.content.Intent("choose"); } public static android.net.Uri[] parseResult(int n, android.content.Intent i) { return n == -1 && i != null ? new android.net.Uri[] { i.data } : null; } } }""",
}
CHECK = """import android.app.Activity; import android.content.*; import android.webkit.*; import java.lang.reflect.*;
public class Check {
    static Object call(Object o, String name, Class<?>[] t, Object... a) throws Exception { Method m = o.getClass().getDeclaredMethod(name, t); m.setAccessible(true); return m.invoke(o, a); }
    static void part(String s) { Context.log.add("== " + s); }
    static Activity main;
    static void result(int code, int answer, Intent i) throws Exception { call(main, "onActivityResult", new Class<?>[] { int.class, int.class, Intent.class }, code, answer, i); }
    static void prompt(String what, String text) { Context.log.add("taken " + WebView.client.onJsPrompt(null, "", what, text, new JsPromptResult())); }
    static void choose() { Context.log.add("taken " + WebView.client.onShowFileChooser(null, v -> Context.log.add("chosen " + (v == null ? "nothing" : v[0])), new WebChromeClient.FileChooserParams())); }
    public static void main(String[] args) throws Exception {
        main = (Activity) Class.forName("app.yumiscript.Main").getConstructor().newInstance();
        part("create"); call(main, "onCreate", new Class<?>[] { android.os.Bundle.class }, (Object) null);
        part("back"); main.onBackPressed(); WebView.back = true; main.onBackPressed();
        Intent file = new Intent(""); file.data = new android.net.Uri("content://f");
        part("choose"); choose(); result(1, -1, file); result(1, -1, file); choose(); result(1, 0, null); Activity.chooser = false; choose(); Activity.chooser = true;
        part("save"); prompt("yumiscript-save", "a b.txt\\nc2V2ZW4="); result(2, -1, file); Context.log.add("file " + ContentResolver.file); result(2, 0, null); ContentResolver.broken = true; result(2, -1, file); prompt("yumiscript-save", "x\\n!!");
        part("notify 24"); prompt("yumiscript-notify", "News\\nTwo\\nlines");
        android.os.Build.VERSION.SDK_INT = 29; part("notify 29"); prompt("yumiscript-notify", "News\\nText");
        android.os.Build.VERSION.SDK_INT = 34; part("notify 34"); prompt("yumiscript-notify", "News\\nText"); Activity.allowed = true; prompt("yumiscript-notify", "News\\nText");
        part("a prompt of the page"); prompt("Your name?", "");
        System.out.println(String.join("\\n", Context.log));
    }
}
"""
WANTED = """== create
super.onCreate
js true
storage true
gesture false
setContentView
load file:///android_asset/index.html
== back
super.onBackPressed
goBack
== choose
start 1 choose
taken true
chosen content://f
start 1 choose
taken true
chosen nothing
toast No application can show files
taken false
== save
start 2 android.intent.action.CREATE_DOCUMENT android.intent.category.OPENABLE application/octet-stream android.intent.extra.TITLE=a b.txt
answer ok
taken true
open content://f
file seven
toast The file could not be saved
answer no
taken true
== notify 24
service notification
notify 1 old 7f010000 [News] [Two
lines] self/4000000 true
answer ok
taken true
== notify 29
service notification
channel yumiscript 3
notify 1 yumiscript 7f010000 [News] [Text] self/4000000 true
answer ok
taken true
== notify 34
ask android.permission.POST_NOTIFICATIONS
answer no
taken true
service notification
channel yumiscript 3
notify 1 yumiscript 7f010000 [News] [Text] self/4000000 true
answer ok
taken true
== a prompt of the page
taken false"""


def drive(dex, work, java_home, enjarify):
    """the log of Check over the classes in the file `dex`"""
    source, classes = Path(work, "src"), Path(work, "classes")
    classes.mkdir(parents=True)
    files = []
    for name, text in STUBS.items():
        path = source / (name + ".java")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("package %s;\n%s\n" % (name.rsplit("/", 1)[0].replace("/", "."), text))
        files.append(path)
    (source / "Check.java").write_text(CHECK)
    run = lambda *words: subprocess.run([str(w) for w in words], capture_output=True, text=True, timeout=200)
    made = run(Path(java_home, "bin/javac"), "-nowarn", "-d", classes, *files, source / "Check.java")
    assert made.returncode == 0, made.stderr
    jar = Path(work, "app.jar")
    made = run(*enjarify, "-o", jar, dex)
    assert made.returncode == 0 and jar.is_file(), made.stdout + made.stderr
    done = run(Path(java_home, "bin/java"), "-Xverify:all", "-cp", f"{classes}:{jar}", "Check")
    return done.stdout.strip() + done.stderr
