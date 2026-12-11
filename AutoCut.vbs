'AutoCut tanpa jendela hitam. Klik dua kali file ini untuk membuka AutoCut.
'Untuk keluar: tombol "Keluar" di aplikasi (atau biarkan, server mati sendiri
'sekitar 15 menit setelah semua tab AutoCut ditutup).
Option Explicit
Dim sh, fs, d, q, rc, i, ok, http, logf
Set sh = CreateObject("WScript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
d = fs.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = d
q = Chr(34)
rc = sh.Run("cmd /c " & q & q & d & "\AutoCut.bat" & q & " --hidden" & q, 0, True)
If rc = 9 Then
  MsgBox "Python 3.10-3.13 tidak ditemukan. Jalankan install.bat dulu.", 16, "AutoCut"
  WScript.Quit 1
End If
ok = False
For i = 1 To 60
  WScript.Sleep 500
  On Error Resume Next
  Set http = CreateObject("MSXML2.ServerXMLHTTP.6.0")
  http.open "GET", "http://127.0.0.1:8765/api/ping", False
  http.send
  If Err.Number = 0 Then
    If http.status = 200 Then ok = True
  End If
  Err.Clear
  On Error GoTo 0
  If ok Then Exit For
Next
If Not ok Then
  logf = d & "\autocut_app.log"
  If MsgBox("AutoCut gagal berjalan." & vbCrLf & vbCrLf & "Buka catatan errornya (autocut_app.log)?" & vbCrLf & _
            "Bisa juga jalankan AutoCut.bat untuk melihat pesan error di jendela hitam.", 20, "AutoCut") = vbYes Then
    If fs.FileExists(logf) Then sh.Run "notepad " & q & logf & q
  End If
End If
