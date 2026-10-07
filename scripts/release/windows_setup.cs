// Single-file Windows setup: managed UI + immutable accepted native kit overlay.
// Compiled with the Windows .NET Framework compiler; no developer runtime needed.
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using System.Web.Script.Serialization;
using Microsoft.Win32.SafeHandles;

namespace Lcrc.LiquidSetup {
    internal static class Package {
        internal const string Version = "__VERSION__";
        internal const string Kit = "__KIT__";
        internal const string ArchiveSha = "__SHA__";
        internal const long ArchiveBytes = __BYTES__;
        internal const string NativeSha = "__NATIVE_SHA__";
        internal const string IconSha = "__ICON_SHA__";
        internal const string Footer = "LCRCSETUPZIP0001"; // exactly 16 ASCII bytes
        internal static string Self { get { return Application.ExecutablePath; } }
        internal static byte[] IconBytes() {
            using(Stream source=System.Reflection.Assembly.GetExecutingAssembly().GetManifestResourceStream("Lcrc.LiquidSetup.Logo.ico")) {
                if(source==null)throw new IOException("The application logo resource is missing.");
                using(MemoryStream buffer=new MemoryStream()) {
                    source.CopyTo(buffer);byte[] bytes=buffer.ToArray();
                    using(SHA256 hash=SHA256.Create())if(Hex(hash.ComputeHash(bytes))!=IconSha)throw new IOException("The application logo integrity check failed.");
                    return bytes;
                }
            }
        }
        internal static SliceStream Open() {
            FileStream file = new FileStream(Self, FileMode.Open, FileAccess.Read, FileShare.Read);
            try {
                if (file.Length < ArchiveBytes + 24) throw new IOException("The installer is incomplete.");
                file.Position = file.Length - 24;
                byte[] footer = new byte[24];
                int read = file.Read(footer, 0, footer.Length);
                if (read != 24 || Encoding.ASCII.GetString(footer, 0, 16) != Footer || BitConverter.ToInt64(footer, 16) != ArchiveBytes)
                    throw new IOException("Installer trailer mismatch. Please obtain the original release again.");
                return new SliceStream(file, file.Length - 24 - ArchiveBytes, ArchiveBytes);
            } catch { file.Dispose(); throw; }
        }
        internal static void Verify() {
            IconBytes();
            using (SliceStream stream = Open()) using (SHA256 hash = SHA256.Create()) {
                if (Hex(hash.ComputeHash(stream)) != ArchiveSha) throw new IOException("Package SHA-256 mismatch. Please obtain the original release again.");
            }
        }
        internal static string Hex(byte[] bytes) { return BitConverter.ToString(bytes).Replace("-", "").ToLowerInvariant(); }
        internal static string HashFile(string path) {
            using (FileStream file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (SHA256 hash = SHA256.Create()) return Hex(hash.ComputeHash(file));
        }
    }

    internal sealed class SliceStream : Stream {
        readonly Stream file; readonly long start, length; long position;
        internal SliceStream(Stream source, long offset, long bytes) { file=source; start=offset; length=bytes; position=0; file.Position=start; }
        public override bool CanRead { get { return true; } }
        public override bool CanSeek { get { return true; } }
        public override bool CanWrite { get { return false; } }
        public override long Length { get { return length; } }
        public override long Position { get { return position; } set { Seek(value, SeekOrigin.Begin); } }
        public override int Read(byte[] buffer, int offset, int count) {
            int size = (int)Math.Min(count, length-position);
            file.Position=start+position;
            int read=file.Read(buffer, offset, size); position+=read; return read;
        }
        public override long Seek(long offset, SeekOrigin origin) {
            long target=checked((origin==SeekOrigin.Begin ? 0 : origin==SeekOrigin.Current ? position : length)+offset);
            if(target<0 || target>length) throw new IOException("ZIP seek exceeds payload bounds.");
            position=target; file.Position=start+target; return target;
        }
        public override void Flush() { }
        public override void SetLength(long value) { throw new NotSupportedException(); }
        public override void Write(byte[] buffer, int offset, int count) { throw new NotSupportedException(); }
        protected override void Dispose(bool disposing) { if(disposing) file.Dispose(); base.Dispose(disposing); }
    }

    internal static class Native {
        [StructLayout(LayoutKind.Sequential)] internal struct Info {
            internal uint Attributes, CreationLow, CreationHigh, AccessLow, AccessHigh,
                WriteLow, WriteHigh, VolumeSerial, SizeHigh, SizeLow, Links, IndexHigh, IndexLow;
        }
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        internal static extern SafeFileHandle CreateFileW(string path,uint access,uint share,IntPtr security,uint mode,uint flags,IntPtr template);
        [DllImport("kernel32.dll", SetLastError=true)]
        internal static extern bool GetFileInformationByHandle(SafeFileHandle handle,out Info info);
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        internal static extern bool CreateDirectoryW(string path,IntPtr security);
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        internal static extern uint GetFileAttributesW(string path);
        internal static string LongPath(string path) { return "\\\\?\\"+Path.GetFullPath(path); }
        internal static uint? Attributes(string path) {
            uint value=GetFileAttributesW(LongPath(path));
            if(value!=UInt32.MaxValue) return value;
            int error=Marshal.GetLastWin32Error();
            if(error==2 || error==3) return null;
            throw new Win32Exception(error,"Cannot establish path attributes: "+path);
        }
        internal static void Ordinary(string path) {
            string walk=Path.GetFullPath(path);
            while(!String.IsNullOrEmpty(walk)) {
                uint? attributes=Attributes(walk);
                if(attributes.HasValue && (attributes.Value & 1024)!=0) throw new IOException("Choose an ordinary directory; a link or junction was found: "+walk);
                if(walk!=Path.GetFullPath(path) && attributes.HasValue && (attributes.Value & 16)==0) throw new IOException("A parent path is a file: "+walk);
                string parent=Path.GetDirectoryName(walk); if(parent==walk) break; walk=parent;
            }
        }
        internal static SafeFileHandle Hold(string path) {
            SafeFileHandle handle=CreateFileW(LongPath(path),0x80,7,IntPtr.Zero,3,0x02200000,IntPtr.Zero);
            if(handle.IsInvalid) { int error=Marshal.GetLastWin32Error();handle.Dispose();throw new Win32Exception(error,"Cannot establish file identity."); }
            return handle;
        }
        internal static string Identity(SafeFileHandle handle) {
            Info info;
            if(!GetFileInformationByHandle(handle,out info)) throw new Win32Exception(Marshal.GetLastWin32Error());
            if((info.Attributes & (1024|1))!=0 || info.VolumeSerial==0 || (info.IndexHigh==0 && info.IndexLow==0) || info.Links!=1)
                throw new IOException("Temporary entry is not an ordinary, unique, writable entity.");
            return info.VolumeSerial.ToString("x8")+":"+info.IndexHigh.ToString("x8")+info.IndexLow.ToString("x8")+":"+info.Attributes.ToString("x8")+":"+info.CreationHigh.ToString("x8")+info.CreationLow.ToString("x8");
        }
        internal static string Identity(string path) { Ordinary(path);using(SafeFileHandle h=Hold(path)) return Identity(h); }
    }

    internal sealed class SetupPaths {
        internal string Parent, Prefix, Temp, Data;
        internal string Models { get { return Path.Combine(Data,"models"); } }
        internal static bool BadPart(string part) {
            return part=="." || part==".." || part.EndsWith(".") || part.EndsWith(" ") ||
                Regex.IsMatch(part,@"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)",RegexOptions.IgnoreCase);
        }
        internal static SetupPaths FromParent(string value) {
            if(String.IsNullOrWhiteSpace(value) || !Regex.IsMatch(value,@"^[A-Za-z]:[\\/]") ||
                value.IndexOfAny(new char[]{'"','%','<','>','|','?','*'})>=0 || value.Any(c=>c<32) || value.Substring(2).Contains(":"))
                throw new IOException("Choose an absolute folder on a local drive, such as D:\\Applications.");
            if(value.Substring(3).Split(new char[]{'\\','/'}).Any(BadPart)) throw new IOException("The folder contains relative segments, reserved names or trailing spaces/dots.");
            string parent=Path.GetFullPath(value);
            if(!Directory.Exists(Path.GetPathRoot(parent))) throw new IOException("The selected drive is unavailable.");
            SetupPaths paths=new SetupPaths {Parent=parent,Prefix=Path.Combine(parent,"LIQUID-Agent"),Temp=Path.Combine(parent,"LIQUID-Agent-Temp"),Data=Path.Combine(parent,"LIQUID-Agent-Data")};
            foreach(string path in new string[]{paths.Parent,paths.Prefix,paths.Temp,paths.Data}) {
                Native.Ordinary(path); uint? a=Native.Attributes(path);
                if(a.HasValue && (a.Value & 16)==0) throw new IOException("A file already occupies the selected location: "+path);
            }
            return paths;
        }
    }

    internal sealed class EntryRecord { internal bool Directory;internal long Bytes;internal string Sha,Identity; }
    internal sealed class Extraction : IDisposable {
        internal readonly string Root;
        readonly string identity;
        readonly SafeFileHandle held;
        readonly Dictionary<string,EntryRecord> expected=new Dictionary<string,EntryRecord>(StringComparer.OrdinalIgnoreCase);
        bool finished;
        internal Extraction(string temp) {
            Native.Ordinary(temp);
            Root=Path.Combine(temp,"setup-"+Guid.NewGuid().ToString("N"));
            if(!Native.CreateDirectoryW(Native.LongPath(Root),IntPtr.Zero)) throw new Win32Exception(Marshal.GetLastWin32Error(),"The dedicated extraction directory could not be created exclusively.");
            held=Native.Hold(Root);identity=Native.Identity(held);
            string marker=Path.Combine(Root,".liquid-setup-owner");
            try {
                using(StreamWriter owner=new StreamWriter(new FileStream(marker,FileMode.CreateNew,FileAccess.Write,FileShare.None),new UTF8Encoding(false)))
                    owner.Write("ai.lcrc.liquid-agent.setup\n"+Path.GetFullPath(Package.Self)+"\n"+Package.ArchiveSha+"\n");
                Record(".liquid-setup-owner",false);
            } catch { held.Dispose();throw new IOException("Extraction initialization failed; the scene was preserved: "+Root); }
        }
        void Record(string name,bool directory) {
            string path=Path.Combine(Root,name.Replace('/','\\'));
            expected.Add(name,new EntryRecord {Directory=directory,Bytes=directory?0:new FileInfo(path).Length,Sha=directory?null:Package.HashFile(path),Identity=Native.Identity(path)});
        }
        void MakeParents(string path) {
            if(String.Equals(path,Root,StringComparison.OrdinalIgnoreCase)) return;
            MakeParents(Path.GetDirectoryName(path));
            string name=path.Substring(Root.Length+1).Replace('\\','/');
            if(expected.ContainsKey(name)) { if(!expected[name].Directory) throw new IOException("ZIP file/directory conflict.");return; }
            Native.Ordinary(path);
            if(Native.Attributes(path).HasValue) throw new IOException("An unknown extraction directory already exists.");
            if(!Native.CreateDirectoryW(Native.LongPath(path),IntPtr.Zero)) throw new Win32Exception(Marshal.GetLastWin32Error());
            Record(name,true);
        }
        static string EntryName(ZipArchiveEntry entry) {
            string name=entry.FullName.TrimEnd('/');
            if(String.IsNullOrEmpty(name) || name.StartsWith("/") || name.Contains("\\") || name.Contains(":") || name.Any(c=>c<32) || name.IndexOfAny(new char[]{'"','<','>','|','?','*'})>=0 ||
                name.Split('/').Any(p=>String.IsNullOrEmpty(p) || SetupPaths.BadPart(p)) || name.Split('/')[0]!=Package.Kit)
                throw new IOException("The ZIP contains an unsafe or ambiguous path.");
            int type=(entry.ExternalAttributes>>16)&0xF000;
            bool dir=entry.FullName.EndsWith("/");
            if(type!=0 && type!=(dir?0x4000:0x8000)) throw new IOException("The ZIP contains links or special entries.");
            return name;
        }
        internal string Extract(Action<int,string> progress) {
            using(SliceStream stream=Package.Open()) using(ZipArchive archive=new ZipArchive(stream,ZipArchiveMode.Read)) {
                HashSet<string> seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                foreach(ZipArchiveEntry entry in archive.Entries) if(!seen.Add(EntryName(entry))) throw new IOException("The ZIP contains duplicate or case-ambiguous paths.");
                int index=0;
                foreach(ZipArchiveEntry entry in archive.Entries) {
                    string name=EntryName(entry), path=Path.GetFullPath(Path.Combine(Root,name.Replace('/','\\')));
                    if(!path.StartsWith(Root+"\\",StringComparison.OrdinalIgnoreCase)) throw new IOException("ZIP path escaped extraction root.");
                    bool directory=entry.FullName.EndsWith("/");
                    if(directory) MakeParents(path);
                    else {
                        MakeParents(Path.GetDirectoryName(path));Native.Ordinary(path);
                        using(Stream source=entry.Open()) using(FileStream target=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None)) source.CopyTo(target);
                        if(new FileInfo(path).Length!=entry.Length) throw new IOException("Extracted file length mismatch.");
                        Record(name,false);
                    }
                    index++;
                    if(index%30==0 || index==archive.Entries.Count) progress(10+(index*55/archive.Entries.Count),"Extracting the complete Web, CLI and scientific runtime… "+index+" / "+archive.Entries.Count);
                }
            }
            return Path.Combine(Root,Package.Kit);
        }
        void VerifyClosure() {
            Native.Ordinary(Root);
            if(Native.Identity(held)!=identity || Native.Identity(Root)!=identity) throw new IOException("Extraction directory identity changed; the scene was preserved.");
            HashSet<string> actual=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            Stack<string> dirs=new Stack<string>();dirs.Push(Root);
            while(dirs.Count>0) foreach(string path in Directory.EnumerateFileSystemEntries(dirs.Pop())) {
                Native.Ordinary(path);string name=path.Substring(Root.Length+1).Replace('\\','/');EntryRecord row;
                if(!expected.TryGetValue(name,out row) || !actual.Add(name) || Native.Identity(path)!=row.Identity || Directory.Exists(path)!=row.Directory)
                    throw new IOException("Unknown or replaced temporary entry was preserved: "+path);
                if(row.Directory) dirs.Push(path);
                else if(new FileInfo(path).Length!=row.Bytes || Package.HashFile(path)!=row.Sha) throw new IOException("Changed temporary file was preserved: "+path);
            }
            if(actual.Count!=expected.Count) throw new IOException("Temporary entries are missing; the scene was preserved.");
        }
        internal void Cleanup() {
            VerifyClosure();
            foreach(KeyValuePair<string,EntryRecord> row in expected.Where(r=>!r.Value.Directory && r.Key!=".liquid-setup-owner").OrderBy(r=>r.Key)) {
                string path=Path.Combine(Root,row.Key.Replace('/','\\'));
                if(Native.Identity(path)!=row.Value.Identity || Package.HashFile(path)!=row.Value.Sha) throw new IOException("File changed before cleanup and was preserved: "+path);
                File.Delete(path);
            }
            foreach(KeyValuePair<string,EntryRecord> row in expected.Where(r=>r.Value.Directory).OrderByDescending(r=>r.Key.Length)) {
                string path=Path.Combine(Root,row.Key.Replace('/','\\'));
                if(Native.Identity(path)!=row.Value.Identity) throw new IOException("Directory changed before cleanup and was preserved: "+path);
                Directory.Delete(path,false);
            }
            string marker=Path.Combine(Root,".liquid-setup-owner");
            if(Native.Identity(marker)!=expected[".liquid-setup-owner"].Identity || Package.HashFile(marker)!=expected[".liquid-setup-owner"].Sha || Native.Identity(Root)!=identity)
                throw new IOException("Final extraction ownership changed; the scene was preserved.");
            File.Delete(marker);held.Dispose();Directory.Delete(Root,false);finished=true;
        }
        public void Dispose() { if(!finished) held.Dispose(); }
    }

    internal sealed class SetupResult { internal bool Passed,ApplicationReady;internal string Error,Log;internal SetupPaths Paths; }
    internal sealed class SetupLog : IDisposable {
        readonly object sync=new object();readonly StreamWriter writer;internal string Failure;
        internal SetupLog(string path) {writer=new StreamWriter(new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.Read),new UTF8Encoding(true));writer.AutoFlush=true;}
        internal void WriteLine(string text) {lock(sync){try{writer.WriteLine(text);}catch(Exception error){if(Failure==null)Failure=error.Message;}}}
        public void Dispose() {lock(sync){try{writer.Dispose();}catch(Exception error){if(Failure==null)Failure=error.Message;}}}
    }
    internal static class Installer {
        internal static string Quote(string text) {
            StringBuilder b=new StringBuilder("\"");int slashes=0;
            foreach(char c in text) {
                if(c=='\\') { slashes++;continue; }
                if(c=='"') { b.Append('\\',slashes*2+1);b.Append(c);slashes=0;continue; }
                b.Append('\\',slashes);slashes=0;b.Append(c);
            }
            b.Append('\\',slashes*2);b.Append('"');return b.ToString();
        }
        internal static SetupResult Run(string parent,string operation,bool noPath,Action<int,string> progress) {
            return Run(parent,operation,noPath,new string[0],false,progress);
        }
        internal static SetupResult Run(string parent,string operation,bool noPath,string[] models,bool shortcuts,Action<int,string> progress) {
            return Run(parent,operation,noPath,models,shortcuts,false,progress);
        }
        internal static SetupResult Run(string parent,string operation,bool noPath,string[] models,bool shortcuts,bool desktop,Action<int,string> progress) {
            SetupResult result=new SetupResult();SetupLog log=null;Extraction extraction=null;bool childExited=true;
            try {
                LocalModels.ValidateTags(models);
                result.Paths=SetupPaths.FromParent(parent);
                progress(0,"Verifying package integrity. Please wait…");Package.Verify();
                foreach(string path in new string[]{result.Paths.Parent,result.Paths.Prefix,result.Paths.Temp,result.Paths.Data}) { Native.Ordinary(path);Directory.CreateDirectory(path);Native.Ordinary(path); }
                result.Log=Path.Combine(result.Paths.Temp,"setup-log-"+Guid.NewGuid().ToString("N")+".txt");
                log=new SetupLog(result.Log);
                log.WriteLine("LIQUID-Agent setup "+Package.Version+" | "+DateTime.UtcNow.ToString("o"));
                log.WriteLine("Archive SHA256: "+Package.ArchiveSha+"\nAction: "+operation+"\nPrefix: "+result.Paths.Prefix+"\nData: "+result.Paths.Data+"\nTemp: "+result.Paths.Temp);
                progress(10,"Preparing extraction…");extraction=new Extraction(result.Paths.Temp);
                string kit=extraction.Extract(progress);
                progress(70,operation=="uninstall"?"Uninstalling the application; independent data will be preserved…":operation=="rollback"?"Checking and restoring the previous version…":"Installing, verifying files and checking the native runtime. This may take several minutes…");
                string script=Path.Combine(kit,operation=="uninstall"?"uninstall.ps1":"install.ps1");
                string system=Environment.GetFolderPath(Environment.SpecialFolder.Windows);
                ProcessStartInfo info=new ProcessStartInfo(Path.Combine(system,@"System32\WindowsPowerShell\v1.0\powershell.exe"));
                string completion="LCRC_SETUP_COMPLETED:"+Guid.NewGuid().ToString("N");
                // Fixed bootstrap; user-selected paths are environment data, never script text.
                string bootstrap="$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);$global:LASTEXITCODE=0;"+
                    "$p=@{Prefix=$env:LCRC_SETUP_PREFIX};if($env:LCRC_SETUP_NOPATH -eq '1'){$p.NoPath=$true};"+
                    "if($env:LCRC_SETUP_ACTION -eq 'install'){$p.DataDirectory=$env:LCRC_SETUP_DATA};"+
                    "if($env:LCRC_SETUP_ACTION -eq 'rollback'){$p.Rollback=$true};"+
                    "try{& $env:LCRC_SETUP_SCRIPT @p;if($LASTEXITCODE -ne 0){exit $LASTEXITCODE};"+
                    // Reuse the unchanged kit's own complete ownership/inventory checks.
                    // Synthetic unit kits lack these two production metadata files.
                    "$kit=Split-Path -Parent $env:LCRC_SETUP_SCRIPT;$common=Join-Path $kit 'installer-common.ps1';$manifest=Join-Path $kit 'payload-manifest.json';"+
                    "if((Test-Path -LiteralPath $common -PathType Leaf) -and (Test-Path -LiteralPath $manifest -PathType Leaf)){"+
                    ". $common;$managed=Join-Path $env:LCRC_SETUP_PREFIX 'share/liquid-agent';$shim=Join-Path $env:LCRC_SETUP_PREFIX 'bin/liquid-agent.cmd';"+
                    "if($env:LCRC_SETUP_ACTION -eq 'uninstall'){if((Test-Path -LiteralPath $managed) -or (Test-Path -LiteralPath $shim)){throw 'The application retirement did not finish.'}}"+
                    "else{$owner=Get-Content -LiteralPath (Join-Path $managed '.liquid-agent-owner.json') -Raw | ConvertFrom-Json;Assert-Managed $managed $owner $env:LCRC_SETUP_PREFIX -RequireReady;"+
                    "$recordedData=(Get-Content -LiteralPath (Join-Path $managed 'data-directory.txt') -Raw).Trim();if(-not [string]::Equals($recordedData,$env:LCRC_SETUP_DATA,[StringComparison]::OrdinalIgnoreCase)){throw 'The installed data location is incomplete or different.'};"+
                    "if($env:LCRC_SETUP_ACTION -eq 'install'){$expected=Read-Manifest $manifest;$current=(Get-Content -LiteralPath (Join-Path $managed 'current-version.txt') -Raw).Trim();"+
                    "if($current -cne $expected.build_id){throw 'The current installed version was not finalized.'};"+
                    "$installedManifest=Join-Path $managed ('versions/'+$current+'/payload-manifest.json');$installedLaunch=Join-Path $managed 'launch.ps1';$kitLaunch=Join-Path $kit 'launch.ps1';"+
                    "if((Get-FileHash -LiteralPath $installedManifest -Algorithm SHA256).Hash -cne (Get-FileHash -LiteralPath $manifest -Algorithm SHA256).Hash -or (Get-FileHash -LiteralPath $installedLaunch -Algorithm SHA256).Hash -cne (Get-FileHash -LiteralPath $kitLaunch -Algorithm SHA256).Hash){throw 'The final installation differs from the verified kit.'}}}};"+
                    "[Console]::WriteLine($env:LCRC_SETUP_COMPLETION);exit 0}catch{[Console]::Error.WriteLine($_.Exception.ToString());exit 1}";
                info.Arguments="-NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand "+Convert.ToBase64String(Encoding.Unicode.GetBytes(bootstrap));
                info.EnvironmentVariables["LCRC_SETUP_SCRIPT"]=script;
                info.EnvironmentVariables["LCRC_SETUP_PREFIX"]=result.Paths.Prefix;
                info.EnvironmentVariables["LCRC_SETUP_DATA"]=result.Paths.Data;
                info.EnvironmentVariables["LCRC_SETUP_NOPATH"]=noPath?"1":"0";
                info.EnvironmentVariables["LCRC_SETUP_ACTION"]=operation;
                info.EnvironmentVariables["LCRC_SETUP_COMPLETION"]=completion;
                info.UseShellExecute=false;info.CreateNoWindow=true;info.RedirectStandardInput=true;info.RedirectStandardOutput=true;info.RedirectStandardError=true;
                info.StandardOutputEncoding=new UTF8Encoding(false);info.StandardErrorEncoding=new UTF8Encoding(false);
                info.WorkingDirectory=kit;
                foreach(string name in new string[]{"TEMP","TMP","TMPDIR"}) info.EnvironmentVariables[name]=result.Paths.Temp;
                info.EnvironmentVariables["PSModuleAnalysisCachePath"]="NUL";
                using(Process process=new Process()) {
                    int completionSeen=0;
                    process.StartInfo=info;
                    process.OutputDataReceived+=(s,e)=>{ if(e.Data!=null) {if(String.Equals(e.Data,completion,StringComparison.Ordinal))System.Threading.Interlocked.Exchange(ref completionSeen,1);log.WriteLine(e.Data);} };
                    process.ErrorDataReceived+=(s,e)=>{ if(e.Data!=null) log.WriteLine("STDERR: "+e.Data); };
                    if(!process.Start()) throw new IOException("Unable to start the installer process.");
                    childExited=false;
                    try {process.StandardInput.Close();process.BeginOutputReadLine();process.BeginErrorReadLine();process.WaitForExit();}
                    finally {
                        // Never clean a kit that a successfully started child may still use.
                        try {process.WaitForExit();childExited=true;}
                        catch(Exception error){log.WriteLine("Child exit could not be established; PID "+process.Id+": "+error.Message);}
                    }
                    if(!childExited) throw new IOException("Installer exit could not be established; the temporary directory was preserved. See the log.");
                    log.WriteLine("Inner installer exit code: "+process.ExitCode);
                    if(process.ExitCode!=0) throw new IOException("Installation failed (exit code "+process.ExitCode+"). See the log. Existing independent data is preserved.");
                    if(System.Threading.Interlocked.CompareExchange(ref completionSeen,0,0)==0)throw new IOException("The inner installer ended before confirming completion. See the log; existing independent data is preserved.");
                }
                result.Passed=true;
                result.ApplicationReady=operation!="uninstall";
                if(operation=="install") {
                    Native.Ordinary(result.Paths.Models);Directory.CreateDirectory(result.Paths.Models);Native.Ordinary(result.Paths.Models);
                    if(shortcuts) Shortcuts.Create(result.Paths,log,desktop);
                    LocalModels.Provision(result.Paths,models,log,progress);
                }
                else if(operation=="uninstall") Shortcuts.RemoveOwned(result.Paths,log);
            } catch(Exception error) { result.Passed=false;result.Error=error.Message;if(log!=null) log.WriteLine(error.ToString()); }
            finally {
                if(extraction!=null) {
                    try {
                        if(!childExited) throw new IOException("The installer child exit is unconfirmed; its extraction is preserved.");
                        progress(95,"Verifying and cleaning the temporary extraction…");extraction.Cleanup();
                    }
                    catch(Exception error) { result.Passed=false;result.Error=(result.Error==null?"":result.Error+"\n")+"Extraction cleanup did not finish; the scene was preserved: "+extraction.Root+"\n"+error.Message;if(log!=null) log.WriteLine(error.ToString()); }
                    extraction.Dispose();
                }
                if(log!=null) {
                    if(log.Failure!=null){result.Passed=false;result.Error=(result.Error==null?"":result.Error+"\n")+"Installation log writing failed: "+log.Failure;}
                    log.WriteLine("Setup result: "+(result.Passed?"passed":"failed"));log.Dispose();
                    if(log.Failure!=null && (result.Error==null || !result.Error.Contains(log.Failure))){result.Passed=false;result.Error=(result.Error==null?"":result.Error+"\n")+"Installation log writing failed: "+log.Failure;}
                }
            }
            return result;
        }
    }

    internal sealed class ModelOption {
        public string Tag {get;private set;} public string Label {get;private set;}
        internal ModelOption(string tag,string label){Tag=tag;Label=label;}
        public override string ToString(){return Label;}
    }
    internal static class LocalModels {
        static object[] Array(Dictionary<string,object> row,string key) {
            object value;
            if(!row.TryGetValue(key,out value) || !(value is System.Collections.IList))throw new IOException("The local model manager returned an invalid "+key+" array.");
            return ((System.Collections.IList)value).Cast<object>().ToArray();
        }
        internal static readonly ModelOption[] Catalog={
            new ModelOption("qwen3.5:4b","Qwen 3.5 4B — about 3.5 GiB download / 7 GiB working memory"),
            new ModelOption("qwen3.5:9b","Qwen 3.5 9B — about 7 GiB download / 12 GiB working memory"),
            new ModelOption("qwen3.8:27b","Qwen 3.8 27B — about 18 GiB download / 24 GiB working memory"),
            new ModelOption("muse-glimmer:30b-q4_K_M","Muse Glimmer 30B — about 17 GiB download / 22 GiB working memory")};
        internal static void ValidateTags(string[] tags){if(tags==null || tags.Distinct().Count()!=tags.Length || tags.Any(t=>!Catalog.Any(c=>c.Tag==t)))throw new IOException("Choose local models from the reviewed catalog.");}
        internal static string NativeExecutable(SetupPaths paths,out string runtime) {
            string managed=Path.Combine(paths.Prefix,@"share\liquid-agent"),pointer=Path.Combine(managed,"current-version.txt");Native.Ordinary(pointer);
            string version=File.ReadAllText(pointer).Trim();if(!Regex.IsMatch(version,@"^[A-Za-z0-9][A-Za-z0-9._+-]*$"))throw new IOException("Installed version identity is invalid.");
            runtime=Path.Combine(managed,@"versions\"+version+@"\runtime");string executable=Path.Combine(runtime,@"native\liquid-agent.exe");Native.Ordinary(executable);
            if(Package.HashFile(executable)!=Package.NativeSha)throw new IOException("Installed native executable differs from the verified package.");return executable;
        }
        internal static string NativeCommand(SetupPaths paths,string[] args,SetupLog log,Action<int,string> progress) {
            string runtime;string executable=NativeExecutable(paths,out runtime);
            ProcessStartInfo info=new ProcessStartInfo(executable,String.Join(" ",args.Select(Installer.Quote)));
            info.UseShellExecute=false;info.CreateNoWindow=true;info.RedirectStandardInput=true;info.RedirectStandardOutput=true;info.RedirectStandardError=true;
            info.StandardOutputEncoding=new UTF8Encoding(false);info.StandardErrorEncoding=new UTF8Encoding(false);info.WorkingDirectory=paths.Data;
            info.EnvironmentVariables["LIQUID_AGENT_RESOURCE_ROOT"]=runtime;info.EnvironmentVariables["LIQUID_AGENT_PACKAGED_ROOT"]=runtime;info.EnvironmentVariables["LIQUID_AGENT_PACKAGED"]="1";
            info.EnvironmentVariables["LIQUID_AGENT_USER_DATA_DIR"]=paths.Data;info.EnvironmentVariables["PYTHONIOENCODING"]="utf-8";info.EnvironmentVariables["PYTHONUNBUFFERED"]="1";
            foreach(string name in new string[]{"TEMP","TMP","TMPDIR"})info.EnvironmentVariables[name]=paths.Temp;
            StringBuilder output=new StringBuilder();object sync=new object();
            using(Process process=new Process()) {
                process.StartInfo=info;
                process.OutputDataReceived+=(s,e)=>{if(e.Data!=null){lock(sync)output.AppendLine(e.Data);log.WriteLine(e.Data);}};
                process.ErrorDataReceived+=(s,e)=>{if(e.Data!=null)log.WriteLine("MODEL STDERR: "+e.Data);};
                if(!process.Start())throw new IOException("Unable to start the local model manager.");
                try{process.StandardInput.Close();process.BeginOutputReadLine();process.BeginErrorReadLine();process.WaitForExit();}
                finally{process.WaitForExit();}
                log.WriteLine("Local model command exit code: "+process.ExitCode);
                if(process.ExitCode!=0)throw new IOException("Local model setup did not finish. The application and existing data are preserved; see the installation log.");
            }
            return output.ToString();
        }
        internal static void Provision(SetupPaths paths,string[] selected,SetupLog log,Action<int,string> progress) {
            if(selected.Length==0)return;
            string store=Path.Combine(paths.Models,"ollama");Native.Ordinary(store);
            progress(80,"Checking the existing local model configuration…");
            JavaScriptSerializer json=new JavaScriptSerializer();
            Dictionary<string,object> listed=json.Deserialize<Dictionary<string,object>>(NativeCommand(paths,new string[]{"local-models","list"},log,progress));
            HashSet<string> ids=new HashSet<string>();
            foreach(object item in Array(listed,"profiles"))ids.Add((string)((Dictionary<string,object>)item)["id"]);
            List<string> missing=new List<string>();
            foreach(string tag in selected) {
                string id;using(SHA256 hash=SHA256.Create())id="local-"+Package.Hex(hash.ComputeHash(Encoding.UTF8.GetBytes(tag))).Substring(0,12);
                if(ids.Contains(id))log.WriteLine("Preserved existing local model profile: "+id);else missing.Add(tag);
            }
            if(missing.Count==0){progress(90,"Selected local model profiles already exist and were preserved.");return;}
            object existingManaged;
            if(listed.TryGetValue("managed",out existingManaged)) {
                Dictionary<string,object> managed=existingManaged as Dictionary<string,object>;
                if(managed==null)throw new IOException("The existing local runtime configuration is invalid and was preserved.");
                if(managed.Count!=0) {
                    object binary,modelsDirectory,port,version;
                    string expectedBinary=Path.Combine(store,@"runtime\v0.34.2\ollama.exe");
                    if(managed.Count!=4 || !managed.TryGetValue("binary",out binary) || !managed.TryGetValue("models_dir",out modelsDirectory) || !managed.TryGetValue("port",out port) || !managed.TryGetValue("runtime_version",out version) ||
                        !String.Equals(binary as string,expectedBinary,StringComparison.OrdinalIgnoreCase) || !String.Equals(modelsDirectory as string,store,StringComparison.OrdinalIgnoreCase) || Convert.ToInt32(port)!=11435 || (version as string)!="v0.34.2")
                        throw new IOException("An existing local runtime uses different settings and was preserved. Add further models from the application's Models page; nothing was downloaded.");
                }
            }
            List<string> args=new List<string>{"local-models","setup","--models-dir",store};foreach(string tag in missing){args.Add("--model");args.Add(tag);}
            progress(80,"Checking available memory and disk space for selected local models…");
            List<string> planArgs=new List<string>(args);planArgs.Add("--dry-run");
            Dictionary<string,object> plan=json.Deserialize<Dictionary<string,object>>(NativeCommand(paths,planArgs.ToArray(),log,progress));
            object[] planned=Array(plan,"models");
            if(planned.Length!=missing.Count || planned.Any(o=>!(bool)((Dictionary<string,object>)o)["eligible"]))
                throw new IOException("At least one selected local model does not fit current memory or disk space. Choose fewer/smaller models; nothing was downloaded.");
            args.Add("--install-runtime");args.Add("--yes");
            progress(85,"Downloading and configuring selected local models. This may take a while; see the log for download details…");
            NativeCommand(paths,args.ToArray(),log,progress);
            string report=Path.Combine(store,"liquid-local-install-report.json");Native.Ordinary(report);
            Dictionary<string,object> result=json.Deserialize<Dictionary<string,object>>(File.ReadAllText(report));
            if(Array(result,"installed").Length!=missing.Count || Array(result,"failed").Length!=0 || Convert.ToInt32(result["skipped"])!=0)
                throw new IOException("Not all selected local models were installed. Existing data is preserved; see the log.");
            progress(90,"Local models installed and registered. The default cloud model has been preserved.");
        }
    }
    internal static class Shortcuts {
        const string Receipt=".liquid-agent-setup-shortcut.json";
        const string Adapter=".liquid-agent-launch.ps1";
        static string Link(SetupPaths paths){return Path.Combine(paths.Prefix,"LIQUID-Agent.lnk");}
        static string AdapterPath(SetupPaths paths){return Path.Combine(paths.Prefix,Adapter);}
        static string IconPath(SetupPaths paths){return Path.Combine(paths.Prefix,"LIQUID-Agent.ico");}
        static string Literal(string value){return "'"+value.Replace("'","''")+"'";}
        static string LaunchSource(SetupPaths paths) {
            // The adapter and direct button fallback share the exact same script.
            // Single-quoted literals keep user-selected paths out of command text.
            return "$ErrorActionPreference='Stop'\r\n$global:LASTEXITCODE=0\r\n$env:TEMP="+Literal(paths.Temp)+"\r\n$env:TMP=$env:TEMP\r\n$env:TMPDIR=$env:TEMP\r\n"+
                "$data="+Literal(paths.Data)+"\r\n$originalLauncher="+Literal(Path.Combine(paths.Prefix,@"share\liquid-agent\launch.ps1"))+"\r\n"+@"
Set-StrictMode -Version Latest
Get-Item -LiteralPath $data -Force | Out-Null
# Use the shipped PowerShell file provider's existing native interop; no Add-Type.
$nativeType=[Microsoft.PowerShell.Commands.InternalSymbolicLinkLinkCodeMethods]
$identityMethod=$nativeType.GetMethod('GetFileInformationByHandle',[Reflection.BindingFlags]'Static,Public,NonPublic')
if($null -eq $identityMethod){throw 'The installed PowerShell file identity API is unavailable.'}
$infoType=$identityMethod.GetParameters()[1].ParameterType.GetElementType()
function Attributes($path) {
  try {return [uint32][IO.File]::GetAttributes($path)}
  catch [IO.FileNotFoundException] {return $null}
  catch [IO.DirectoryNotFoundException] {return $null}
}
function Ordinary($path) {
  $full=[IO.Path]::GetFullPath($path);$walk=$full
  while(-not [string]::IsNullOrEmpty($walk)) {
    $attributes=Attributes $walk
    if($null -ne $attributes -and ($attributes -band 1024)){throw 'A linked or reparse launch-state path was preserved.'}
    if($walk -ne $full -and $null -ne $attributes -and -not ($attributes -band 16)){throw 'A launch-state ancestor is not a directory.'}
    $next=[IO.Path]::GetDirectoryName($walk);if($next -eq $walk){break};$walk=$next
  }
}
function Field($info,$name) {return $infoType.GetField($name,[Reflection.BindingFlags]'Instance,Public,NonPublic').GetValue($info)}
function Identity($stream) {
  $arguments=[object[]]@($stream.SafeFileHandle.DangerousGetHandle(),[Activator]::CreateInstance($infoType))
  if(-not $identityMethod.Invoke($null,$arguments)){throw 'Cannot establish launch-state file identity.'}
  $info=$arguments[1];$attributes=Field $info 'FileAttributes';$volume=Field $info 'VolumeSerialNumber'
  $high=Field $info 'FileIndexHigh';$low=Field $info 'FileIndexLow';$creation=Field $info 'CreationTime'
  if(($attributes -band (1024 -bor 1 -bor 16)) -or (Field $info 'NumberOfLinks') -ne 1 -or $volume -eq 0 -or ($high -eq 0 -and $low -eq 0)){throw 'An unsafe, read-only or hard-linked launch-state file was preserved.'}
  return ('{0:x8}:{1:x8}{2:x8}:{3:x8}{4:x8}' -f $volume,$high,$low,$creation.dwHighDateTime,$creation.dwLowDateTime)
}
function Hash($stream) {
  $stream.Position=0;$algorithm=[Security.Cryptography.SHA256]::Create()
  try {return [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-','').ToLowerInvariant()}
  finally {$algorithm.Dispose()}
}
function Unchanged($path,$expectedIdentity,$expectedSha) {
  Ordinary $path;$stream=[IO.File]::Open($path,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read)
  try {if((Identity $stream) -ne $expectedIdentity -or (Hash $stream) -ne $expectedSha){throw 'A changed launch-state entry was preserved.'};Ordinary $path}
  finally {$stream.Dispose()}
}
function ReadPrimary($path) {
  Ordinary $path;$stream=[IO.File]::Open($path,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read)
  try {
    $identity=Identity $stream;$checksum=Hash $stream
    if($stream.Length -gt 16384){throw 'An oversized launch-state file was preserved.'}
    $stream.Position=0;$reader=[IO.StreamReader]::new($stream,[Text.UTF8Encoding]::new($false),$true,1024,$true)
    try {$state=$reader.ReadToEnd() | ConvertFrom-Json} finally {$reader.Dispose()}
    $properties=@($state.PSObject.Properties.Name | Sort-Object)
    if($properties.Count -ne 4 -or ($properties -join ',') -cne 'data_directory,port,product,schema_version' -or
       $state.schema_version -isnot [int] -or $state.schema_version -ne 1 -or
       $state.product -isnot [string] -or $state.product -cne 'ai.lcrc.liquid-agent.web-port' -or
       $state.data_directory -isnot [string] -or -not [string]::Equals($state.data_directory,$data,[StringComparison]::OrdinalIgnoreCase) -or
       $state.port -isnot [int] -or $state.port -lt 1 -or $state.port -gt 65535 -or $state.port -eq 8765){throw 'An unknown or invalid launch-state file was preserved.'}
    if((Identity $stream) -ne $identity -or (Hash $stream) -ne $checksum){throw 'The launch-state file changed and was preserved.'}
    Unchanged $path $identity $checksum;return $state.port
  } finally {$stream.Dispose()}
}
function TryPort([int]$wanted) {
  $listener=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,$wanted)
  try {$listener.Server.ExclusiveAddressUse=$true;$listener.Start();return $listener.LocalEndpoint.Port}
  catch {
    $portFailure=$_.Exception;while($null -ne $portFailure.InnerException){$portFailure=$portFailure.InnerException}
    if($wanted -ne 0 -and $portFailure -is [Net.Sockets.SocketException] -and $portFailure.NativeErrorCode -in @(10048,10013)){return $null};throw
  } finally {$listener.Stop()}
}
function NewPort {do {$selected=TryPort 0} while($selected -eq 8765);return $selected}
$stateDirectory=[IO.Path]::Combine($data,'tasks')
Ordinary $stateDirectory
if($null -eq (Attributes $stateDirectory)){[IO.Directory]::CreateDirectory($stateDirectory) | Out-Null}
Ordinary $stateDirectory
if(-not ((Attributes $stateDirectory) -band 16)){throw 'The launch-state tasks path is not an ordinary directory.'}
$statePath=[IO.Path]::Combine($stateDirectory,'.liquid-agent-web-port.json')
Ordinary $statePath
if($null -ne (Attributes $statePath)) {$primary=ReadPrimary $statePath}
else {
    $lockPath=[IO.Path]::Combine($stateDirectory,'.liquid-agent-web-port.lock');$lock=$null;$stage=$null;$stageIdentity=$null;$stageSha=$null
  try {
    for($attempt=0;$attempt -lt 20;$attempt++) {
      Ordinary $lockPath;$lockAttributes=Attributes $lockPath
      if($null -ne $lockAttributes -and ($lockAttributes -band (1024 -bor 1 -bor 16))){throw 'An unsafe launch-state lock was preserved.'}
      try {$lock=[IO.FileStream]::new($lockPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None,4096,[IO.FileOptions]::DeleteOnClose);break}
      catch {$lockFailure=$_.Exception;while($null -ne $lockFailure.InnerException){$lockFailure=$lockFailure.InnerException};if(($lockFailure.HResult -band 65535) -notin @(5,32,33,80,183) -or $attempt -eq 19){throw};Start-Sleep -Milliseconds 100}
    }
    $lockIdentity=Identity $lock
    Ordinary $statePath
    if($null -ne (Attributes $statePath)) {$primary=ReadPrimary $statePath}
    else {
      $primary=NewPort
      $json=[ordered]@{schema_version=1;product='ai.lcrc.liquid-agent.web-port';data_directory=$data;port=$primary} | ConvertTo-Json -Compress
      $bytes=[Text.UTF8Encoding]::new($false).GetBytes($json)
      $stage=$statePath+'.new-'+[Guid]::NewGuid().ToString('N');Ordinary $stage
      $stream=[IO.File]::Open($stage,[IO.FileMode]::CreateNew,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None)
      try {$stream.Write($bytes,0,$bytes.Length);$stream.Flush();$stageIdentity=Identity $stream;$stageSha=Hash $stream} finally {$stream.Dispose()}
      Unchanged $stage $stageIdentity $stageSha;Ordinary $statePath
      [IO.File]::Move($stage,$statePath);$stage=$null
      Unchanged $statePath $stageIdentity $stageSha
    }
    if((Identity $lock) -ne $lockIdentity){throw 'Launch-state lock identity changed.'}
  } finally {
    try {if($null -ne $stage -and $null -ne $stageIdentity -and $null -ne $stageSha){Unchanged $stage $stageIdentity $stageSha;[IO.File]::Delete($stage)}}
    finally {if($null -ne $lock){$lock.Dispose()}}
  }
}
# Retain the primary origin if it is temporarily busy; never open that service.
$port=TryPort $primary;if($null -eq $port){$port=NewPort}
& $originalLauncher web --port $port
exit $LASTEXITCODE
";
        }
        static string ExpectedAdapterSha(SetupPaths paths) {
            UTF8Encoding encoding=new UTF8Encoding(true);
            using(SHA256 hash=SHA256.Create())return Package.Hex(hash.ComputeHash(encoding.GetPreamble().Concat(encoding.GetBytes(LaunchSource(paths))).ToArray()));
        }
        internal static string LaunchArguments(SetupPaths paths) {
            // Direct Process.Start has no WScript shortcut argument truncation.
            return "-NoProfile -ExecutionPolicy Bypass -EncodedCommand "+Convert.ToBase64String(Encoding.Unicode.GetBytes(LaunchSource(paths)));
        }
        static string AdapterArguments(SetupPaths paths) {
            string arguments="-NoProfile -ExecutionPolicy Bypass -File "+Installer.Quote(AdapterPath(paths));
            if(arguments.Length>1023)throw new IOException("The installation path is too long for a Windows launch shortcut. Choose a shorter parent folder.");
            return arguments;
        }
        static string PowerShell(){return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),@"System32\WindowsPowerShell\v1.0\powershell.exe");}
        internal static void Launch(SetupPaths paths) {
            string launch=Path.Combine(paths.Prefix,@"share\liquid-agent\launch.ps1");Native.Ordinary(launch);
            Native.Ordinary(paths.Temp);Native.Ordinary(paths.Data);
            Dictionary<string,object> row=Owned(paths);
            bool adapter=row!=null && row.ContainsKey("adapter_path") && row.ContainsKey("schema_version") && (int)row["schema_version"]==5 && row.ContainsKey("port_mode") && (string)row["port_mode"]=="automatic";
            if(adapter && (string)row["adapter_sha256"]!=ExpectedAdapterSha(paths))throw new IOException("The saved launcher belongs to a different setup revision. Reinstall before launching.");
            ProcessStartInfo info=new ProcessStartInfo(PowerShell(),adapter?AdapterArguments(paths):LaunchArguments(paths));
            info.UseShellExecute=false;info.CreateNoWindow=true;info.RedirectStandardInput=true;info.WorkingDirectory=paths.Data;
            foreach(string name in new string[]{"TEMP","TMP","TMPDIR"})info.EnvironmentVariables[name]=paths.Temp;
            using(Process process=Process.Start(info)) {
                if(process==null)throw new IOException("Unable to start the Web launcher.");
                process.StandardInput.Close();
            }
        }
        static string DesktopLink() {
            string directory=Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            if(String.IsNullOrEmpty(directory))throw new IOException("The current user's desktop folder is unavailable.");
            Native.Ordinary(directory);
            uint? attributes=Native.Attributes(directory);
            if(!attributes.HasValue || (attributes.Value & 16)==0)throw new IOException("The current user's desktop folder is unavailable.");
            return Path.Combine(directory,"LIQUID-Agent.lnk");
        }
        static void AssertLink(string path,string checksum,string identity) {
            Native.Ordinary(path);
            string actualIdentity=Native.Identity(path);
            if(!Regex.IsMatch(checksum??"",@"^[0-9a-f]{64}$") || Package.HashFile(path)!=checksum ||
                (identity!=null && actualIdentity!=identity))throw new IOException("An edited installer-owned launch file was preserved: "+path);
        }
        static Dictionary<string,object> Owned(SetupPaths paths) {
            string receipt=Path.Combine(paths.Prefix,Receipt);Native.Ordinary(receipt);
            if(!Native.Attributes(receipt).HasValue)return null;
            string receiptIdentity=Native.Identity(receipt),receiptSha=Package.HashFile(receipt);
            Dictionary<string,object> row=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(File.ReadAllText(receipt));
            if((string)row["product"]!="ai.lcrc.liquid-agent.setup-shortcut" ||
                !String.Equals((string)row["prefix"],paths.Prefix,StringComparison.OrdinalIgnoreCase) ||
                !String.Equals((string)row["path"],Link(paths),StringComparison.OrdinalIgnoreCase))throw new IOException("An unrelated shortcut receipt was preserved.");
            bool modern=row.ContainsKey("schema_version");
            if(modern && !(row["schema_version"] is int))throw new IOException("An invalid launch configuration version was preserved.");
            int schema=modern?(int)row["schema_version"]:0;
            if(modern && ((schema!=2 && schema!=3 && schema!=4 && schema!=5) ||
                !String.Equals((string)row["temp_directory"],paths.Temp,StringComparison.OrdinalIgnoreCase)))throw new IOException("An unrelated shortcut configuration was preserved.");
            if(row.ContainsKey("web_port") && (!(row["web_port"] is int) || (int)row["web_port"]<1 || (int)row["web_port"]>65535))throw new IOException("A legacy Web port configuration is invalid and was preserved.");
            if(schema==3 && (!row.ContainsKey("web_port") || !row.ContainsKey("adapter_path")))throw new IOException("An incomplete launch configuration was preserved.");
            if((schema==4 || schema==5) && (row.ContainsKey("web_port") || !row.ContainsKey("port_mode") || (row["port_mode"] as string)!="automatic" || !row.ContainsKey("adapter_path") || !row.ContainsKey("icon_path")))throw new IOException("An incomplete automatic launch configuration was preserved.");
            AssertLink(Link(paths),(string)row["sha256"],modern?(string)row["root_identity"]:null);
            if(row.ContainsKey("desktop_path")) {
                string desktop=(string)row["desktop_path"];
                if(!String.Equals(desktop,DesktopLink(),StringComparison.OrdinalIgnoreCase))throw new IOException("The recorded desktop location changed; its existing shortcut was preserved.");
                AssertLink(desktop,(string)row["desktop_sha256"],(string)row["desktop_identity"]);
            }
            if(row.ContainsKey("adapter_path")) {
                if(!String.Equals((string)row["adapter_path"],AdapterPath(paths),StringComparison.OrdinalIgnoreCase))throw new IOException("An unrelated launch adapter was preserved.");
                AssertLink(AdapterPath(paths),(string)row["adapter_sha256"],(string)row["adapter_identity"]);
            }
            if(row.ContainsKey("icon_path")) {
                if(!String.Equals((string)row["icon_path"],IconPath(paths),StringComparison.OrdinalIgnoreCase))throw new IOException("An unrelated launch icon was preserved.");
                AssertLink(IconPath(paths),(string)row["icon_sha256"],(string)row["icon_identity"]);
            }
            if(Native.Identity(receipt)!=receiptIdentity || Package.HashFile(receipt)!=receiptSha)throw new IOException("The shortcut receipt changed and was preserved.");
            row["_receipt_identity"]=receiptIdentity;row["_receipt_sha256"]=receiptSha;
            return row;
        }
        static void AssertReceipt(SetupPaths paths,Dictionary<string,object> row) {
            string receipt=Path.Combine(paths.Prefix,Receipt);Native.Ordinary(receipt);
            if(Native.Identity(receipt)!=(string)row["_receipt_identity"] || Package.HashFile(receipt)!=(string)row["_receipt_sha256"])throw new IOException("The shortcut receipt changed; it was preserved.");
        }
        static string CreateStagedAdapter(SetupPaths paths) {
            string stage=AdapterPath(paths)+".new-"+Guid.NewGuid().ToString("N");Native.Ordinary(stage);
            // The BOM is required for Windows PowerShell 5.1 to read Unicode paths.
            using(StreamWriter writer=new StreamWriter(new FileStream(stage,FileMode.CreateNew,FileAccess.Write,FileShare.None),new UTF8Encoding(true)))writer.Write(LaunchSource(paths));
            Native.Identity(stage);return stage;
        }
        static byte[] VerifiedIcon() {
            byte[] bytes=Package.IconBytes();
            using(SHA256 hash=SHA256.Create())if(Package.Hex(hash.ComputeHash(bytes))!=Package.IconSha)throw new IOException("The embedded LIQUID-Agent icon checksum is invalid.");
            if(bytes.Length<6 || bytes[0]!=0 || bytes[1]!=0 || bytes[2]!=1 || bytes[3]!=0 || BitConverter.ToUInt16(bytes,4)==0)throw new IOException("The embedded LIQUID-Agent icon format is invalid.");
            using(MemoryStream stream=new MemoryStream(bytes))using(System.Drawing.Icon icon=new System.Drawing.Icon(stream))if(icon.Width<1 || icon.Height<1)throw new IOException("The embedded LIQUID-Agent icon cannot be loaded.");
            return bytes;
        }
        static string CreateStagedIcon(SetupPaths paths,byte[] bytes) {
            string stage=IconPath(paths)+".new-"+Guid.NewGuid().ToString("N");Native.Ordinary(stage);
            using(FileStream file=new FileStream(stage,FileMode.CreateNew,FileAccess.Write,FileShare.None))file.Write(bytes,0,bytes.Length);
            Native.Identity(stage);return stage;
        }
        static EntryRecord PinStage(string path) {
            if(path==null)return null;
            return new EntryRecord{Identity=Native.Identity(path),Sha=Package.HashFile(path)};
        }
        static string CreateStagedLink(SetupPaths paths,string target,string arguments) {
            string stage=Path.Combine(Path.GetDirectoryName(target),".liquid-shortcut-"+Guid.NewGuid().ToString("N")+".lnk");
            Native.Ordinary(stage);if(Native.Attributes(stage).HasValue)throw new IOException("The new shortcut staging name already exists.");
            object shell=null,shortcut=null,readback=null;
            try {
                shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
                shortcut=shell.GetType().InvokeMember("CreateShortcut",System.Reflection.BindingFlags.InvokeMethod,null,shell,new object[]{stage});
                Type type=shortcut.GetType();
                type.InvokeMember("TargetPath",System.Reflection.BindingFlags.SetProperty,null,shortcut,new object[]{PowerShell()});
                type.InvokeMember("Arguments",System.Reflection.BindingFlags.SetProperty,null,shortcut,new object[]{arguments});
                type.InvokeMember("WorkingDirectory",System.Reflection.BindingFlags.SetProperty,null,shortcut,new object[]{paths.Data});
                type.InvokeMember("WindowStyle",System.Reflection.BindingFlags.SetProperty,null,shortcut,new object[]{7});
                type.InvokeMember("IconLocation",System.Reflection.BindingFlags.SetProperty,null,shortcut,new object[]{IconPath(paths)+",0"});
                type.InvokeMember("Save",System.Reflection.BindingFlags.InvokeMethod,null,shortcut,null);
                Marshal.FinalReleaseComObject(shortcut);shortcut=null;
                readback=shell.GetType().InvokeMember("CreateShortcut",System.Reflection.BindingFlags.InvokeMethod,null,shell,new object[]{stage});
                Type observed=readback.GetType();
                string savedArguments=(string)observed.InvokeMember("Arguments",System.Reflection.BindingFlags.GetProperty,null,readback,null);
                string savedTarget=(string)observed.InvokeMember("TargetPath",System.Reflection.BindingFlags.GetProperty,null,readback,null);
                string savedDirectory=(string)observed.InvokeMember("WorkingDirectory",System.Reflection.BindingFlags.GetProperty,null,readback,null);
                int savedWindow=Convert.ToInt32(observed.InvokeMember("WindowStyle",System.Reflection.BindingFlags.GetProperty,null,readback,null));
                string savedIcon=(string)observed.InvokeMember("IconLocation",System.Reflection.BindingFlags.GetProperty,null,readback,null);
                if(savedArguments!=arguments || !String.Equals(savedTarget,PowerShell(),StringComparison.OrdinalIgnoreCase) ||
                    !String.Equals(savedDirectory,paths.Data,StringComparison.OrdinalIgnoreCase) || savedWindow!=7 || !String.Equals(savedIcon,IconPath(paths)+",0",StringComparison.OrdinalIgnoreCase))
                    throw new IOException("Windows changed or truncated the launch shortcut. The staged file was preserved; choose a shorter parent folder.");
                Native.Ordinary(stage);Native.Identity(stage);return stage;
            } finally {if(readback!=null)Marshal.FinalReleaseComObject(readback);if(shortcut!=null)Marshal.FinalReleaseComObject(shortcut);if(shell!=null)Marshal.FinalReleaseComObject(shell);}
        }
        static void SaveReceipt(SetupPaths paths,Dictionary<string,object> row,Dictionary<string,object> prior) {
            string receipt=Path.Combine(paths.Prefix,Receipt),stage=receipt+".new-"+Guid.NewGuid().ToString("N");Native.Ordinary(stage);
            using(StreamWriter writer=new StreamWriter(new FileStream(stage,FileMode.CreateNew,FileAccess.Write,FileShare.None),new UTF8Encoding(false)))writer.Write(new JavaScriptSerializer().Serialize(row));
            if(prior==null)File.Move(stage,receipt);
            else {
                AssertReceipt(paths,prior);
                File.Replace(stage,receipt,null);
            }
        }
        internal static void Create(SetupPaths paths,SetupLog log){Create(paths,log,false);}
        internal static void Create(SetupPaths paths,SetupLog log,bool desktop) {
            string arguments=AdapterArguments(paths);
            byte[] iconBytes=VerifiedIcon();
            Dictionary<string,object> prior=Owned(paths);string link=Link(paths);Native.Ordinary(link);
            if(prior==null && Native.Attributes(link).HasValue){log.WriteLine("An existing unrelated launch shortcut was preserved: "+link);return;}
            string adapter=AdapterPath(paths);Native.Ordinary(adapter);
            string icon=IconPath(paths);Native.Ordinary(icon);
            bool ownedAdapter=prior!=null && prior.ContainsKey("adapter_path");
            bool ownedIcon=prior!=null && prior.ContainsKey("icon_path");
            if(!ownedAdapter && Native.Attributes(adapter).HasValue)throw new IOException("An unrelated launch adapter was preserved: "+adapter);
            if(!ownedIcon && Native.Attributes(icon).HasValue)throw new IOException("An unrelated launch icon was preserved: "+icon);
            bool refresh=prior==null || !ownedAdapter || !ownedIcon || !prior.ContainsKey("schema_version") || (int)prior["schema_version"]!=5 || !prior.ContainsKey("port_mode") || (prior["port_mode"] as string)!="automatic" || (string)prior["icon_sha256"]!=Package.IconSha || (string)prior["adapter_sha256"]!=ExpectedAdapterSha(paths);
            string desktopTarget=prior!=null && prior.ContainsKey("desktop_path")?(string)prior["desktop_path"]:null;
            bool newDesktop=false;
            if(desktop && desktopTarget==null) {
                string candidate=DesktopLink();Native.Ordinary(candidate);
                if(Native.Attributes(candidate).HasValue)log.WriteLine("An existing unrelated desktop shortcut was preserved: "+candidate);
                else {desktopTarget=candidate;newDesktop=true;}
            }
            // Verify every saved shortcut before installing any staged file.
            string adapterStage=refresh?CreateStagedAdapter(paths):null;
            string iconStage=refresh?CreateStagedIcon(paths,iconBytes):null;
            string linkStage=refresh?CreateStagedLink(paths,link,arguments):null;
            string desktopStage=desktopTarget!=null && (refresh || newDesktop)?CreateStagedLink(paths,desktopTarget,arguments):null;
            EntryRecord adapterRecord=PinStage(adapterStage),iconRecord=PinStage(iconStage),linkRecord=PinStage(linkStage),desktopRecord=PinStage(desktopStage);
            if(prior!=null)AssertReceipt(paths,prior);
            if(refresh) {
                AssertLink(iconStage,iconRecord.Sha,iconRecord.Identity);
                if(ownedIcon){AssertLink(icon,(string)prior["icon_sha256"],(string)prior["icon_identity"]);File.Replace(iconStage,icon,null);}
                else File.Move(iconStage,icon);
                AssertLink(icon,Package.IconSha,null);
                AssertLink(adapterStage,adapterRecord.Sha,adapterRecord.Identity);
                if(ownedAdapter){AssertLink(adapter,(string)prior["adapter_sha256"],(string)prior["adapter_identity"]);File.Replace(adapterStage,adapter,null);}
                else File.Move(adapterStage,adapter);
                AssertLink(adapter,adapterRecord.Sha,null);
                AssertLink(linkStage,linkRecord.Sha,linkRecord.Identity);
                if(prior==null)File.Move(linkStage,link);
                else {AssertLink(link,(string)prior["sha256"],prior.ContainsKey("root_identity")?(string)prior["root_identity"]:null);File.Replace(linkStage,link,null);}
                AssertLink(link,linkRecord.Sha,null);
                log.WriteLine("Created or updated the owned launch file and shortcut: "+link);
            }
            if(desktopStage!=null) {
                AssertLink(desktopStage,desktopRecord.Sha,desktopRecord.Identity);
                if(newDesktop)File.Move(desktopStage,desktopTarget);
                else {AssertLink(desktopTarget,(string)prior["desktop_sha256"],(string)prior["desktop_identity"]);File.Replace(desktopStage,desktopTarget,null);}
                AssertLink(desktopTarget,desktopRecord.Sha,null);
                log.WriteLine("Created or updated the owned desktop shortcut: "+desktopTarget);
            }
            Dictionary<string,object> row=new Dictionary<string,object>{{"schema_version",5},{"product","ai.lcrc.liquid-agent.setup-shortcut"},
                {"prefix",paths.Prefix},{"path",link},{"sha256",Package.HashFile(link)},{"root_identity",Native.Identity(link)},{"temp_directory",paths.Temp},{"port_mode","automatic"},
                {"adapter_path",adapter},{"adapter_sha256",Package.HashFile(adapter)},{"adapter_identity",Native.Identity(adapter)},
                {"icon_path",icon},{"icon_sha256",Package.HashFile(icon)},{"icon_identity",Native.Identity(icon)}};
            if(desktopTarget!=null) {
                row["desktop_path"]=desktopTarget;row["desktop_sha256"]=Package.HashFile(desktopTarget);row["desktop_identity"]=Native.Identity(desktopTarget);
            }
            SaveReceipt(paths,row,prior);
        }
        internal static void RemoveOwned(SetupPaths paths,SetupLog log) {
            Dictionary<string,object> row=Owned(paths);if(row==null)return;
            // Owned validates the complete recorded set, including the adapter.
            AssertReceipt(paths,row);
            if(row.ContainsKey("desktop_path")){AssertLink((string)row["desktop_path"],(string)row["desktop_sha256"],(string)row["desktop_identity"]);File.Delete((string)row["desktop_path"]);}
            AssertLink(Link(paths),(string)row["sha256"],row.ContainsKey("root_identity")?(string)row["root_identity"]:null);File.Delete(Link(paths));
            if(row.ContainsKey("adapter_path")){AssertLink(AdapterPath(paths),(string)row["adapter_sha256"],(string)row["adapter_identity"]);File.Delete(AdapterPath(paths));}
            if(row.ContainsKey("icon_path")){AssertLink(IconPath(paths),(string)row["icon_sha256"],(string)row["icon_identity"]);File.Delete(IconPath(paths));}
            string receipt=Path.Combine(paths.Prefix,Receipt);
            AssertReceipt(paths,row);
            File.Delete(receipt);log.WriteLine("Removed the unchanged installer-owned launch shortcuts.");
        }
    }

    internal sealed class SetupForm : Form {
        readonly TextBox parent=new TextBox();readonly Button browse=new Button(),start=new Button(),close=new Button(),launch=new Button(),viewLog=new Button();
        readonly ComboBox operation=new ComboBox();readonly CheckedListBox models=new CheckedListBox();
        readonly CheckBox desktopOption=new CheckBox();
        readonly Label preview=new Label(),status=new Label();readonly ProgressBar progress=new ProgressBar();
        readonly BackgroundWorker worker=new BackgroundWorker();bool running;SetupResult result;
        internal SetupForm() {
            Text="LIQUID-Agent Setup";StartPosition=FormStartPosition.CenterScreen;ClientSize=new Size(780,730);MinimumSize=new Size(660,640);MaximizeBox=false;
            Icon=System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            Font=new Font("Segoe UI",9);BackColor=Color.White;AutoScaleMode=AutoScaleMode.Dpi;
            Panel footer=new Panel {Dock=DockStyle.Bottom,Height=145,Padding=new Padding(26,8,26,16)};Controls.Add(footer);
            Panel content=new Panel {Dock=DockStyle.Fill,AutoScroll=true,Padding=new Padding(26,0,26,0)};Controls.Add(content);content.BringToFront();
            Label title=new Label {Text="Install LIQUID-Agent",Font=new Font("Segoe UI",19,FontStyle.Bold)};title.SetBounds(26,20,710,45);content.Controls.Add(title);
            Label intro=new Label {Text="Complete Web workspace and CLI · "+Package.Version+" (Windows x64)\nChoose one parent folder for the application, temporary files and independent data."};intro.SetBounds(28,77,710,43);content.Controls.Add(intro);
            Label location=new Label {Text="Installation location (parent folder)"};location.SetBounds(28,130,690,23);content.Controls.Add(location);
            parent.SetBounds(28,160,580,28);parent.Anchor=AnchorStyles.Top|AnchorStyles.Left|AnchorStyles.Right;parent.AccessibleName="Installation parent folder";parent.Text=Directory.Exists(@"D:\")?@"D:\":Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);content.Controls.Add(parent);
            browse.Text="Browse…";browse.SetBounds(623,157,106,32);browse.Anchor=AnchorStyles.Top|AnchorStyles.Right;content.Controls.Add(browse);
            preview.SetBounds(28,201,700,79);preview.ForeColor=Color.FromArgb(65,75,90);preview.Anchor=AnchorStyles.Top|AnchorStyles.Left|AnchorStyles.Right;content.Controls.Add(preview);
            Label action=new Label {Text="Operation"};action.SetBounds(28,291,75,26);content.Controls.Add(action);
            operation.DropDownStyle=ComboBoxStyle.DropDownList;operation.Items.AddRange(new object[]{"Install / reinstall","Uninstall (keep data)","Restore previous version"});operation.SelectedIndex=0;operation.SetBounds(107,286,292,30);content.Controls.Add(operation);
            Label modelTitle=new Label {Text="Optional local AI models",Font=new Font("Segoe UI",10,FontStyle.Bold)};modelTitle.SetBounds(28,332,690,26);content.Controls.Add(modelTitle);
            Label modelNote=new Label {Text="Select only what you need. Download sizes and memory requirements are estimates.\nDownloads use the internet; available disk space and memory are checked first."};modelNote.SetBounds(28,362,700,43);content.Controls.Add(modelNote);
            models.CheckOnClick=true;models.BorderStyle=BorderStyle.FixedSingle;models.SetBounds(28,413,701,102);models.Anchor=AnchorStyles.Top|AnchorStyles.Left|AnchorStyles.Right;models.AccessibleName="Optional local models";
            foreach(ModelOption model in LocalModels.Catalog)models.Items.Add(model.Label,false);content.Controls.Add(models);
            desktopOption.Text="Create desktop shortcut";desktopOption.Checked=true;desktopOption.SetBounds(28,527,700,28);content.Controls.Add(desktopOption);
            Label note=new Label {Text="Existing independent data is preserved. Local models are stored under LIQUID-Agent-Data.\nInstallation logs are saved in LIQUID-Agent-Temp. You can close the window after completion."};note.SetBounds(28,568,700,44);content.Controls.Add(note);
            status.Text="Ready. Click Install to begin.";status.SetBounds(28,9,700,45);status.Anchor=AnchorStyles.Top|AnchorStyles.Left|AnchorStyles.Right;footer.Controls.Add(status);
            progress.SetBounds(28,61,701,18);progress.Anchor=AnchorStyles.Top|AnchorStyles.Left|AnchorStyles.Right;footer.Controls.Add(progress);
            launch.Text="Launch LIQUID-Agent";launch.SetBounds(28,94,173,36);launch.Visible=false;footer.Controls.Add(launch);
            viewLog.Text="View log";viewLog.SetBounds(213,94,100,36);viewLog.Visible=false;footer.Controls.Add(viewLog);
            start.Text="Install";start.SetBounds(497,94,124,36);start.Anchor=AnchorStyles.Top|AnchorStyles.Right;footer.Controls.Add(start);
            close.Text="Close";close.SetBounds(634,94,95,36);close.Anchor=AnchorStyles.Top|AnchorStyles.Right;footer.Controls.Add(close);
            AcceptButton=start;CancelButton=close;
            parent.TextChanged+=(s,e)=>UpdatePreview();UpdatePreview();
            browse.Click+=(s,e)=>{using(FolderBrowserDialog dialog=new FolderBrowserDialog()){dialog.Description="Select the parent folder. The three LIQUID-Agent folders will be created inside it.";dialog.ShowNewFolderButton=true;if(Directory.Exists(parent.Text))dialog.SelectedPath=parent.Text;if(dialog.ShowDialog(this)==DialogResult.OK)parent.Text=dialog.SelectedPath;}};
            operation.SelectedIndexChanged+=(s,e)=>{start.Text=operation.SelectedIndex==1?"Uninstall":operation.SelectedIndex==2?"Restore":"Install";models.Enabled=desktopOption.Enabled=operation.SelectedIndex==0;};
            close.Click+=(s,e)=>Close();FormClosing+=(s,e)=>{if(running)e.Cancel=true;};
            launch.Click+=(s,e)=>{try{Shortcuts.Launch(result.Paths);}catch(Exception error){status.Text="Unable to launch LIQUID-Agent: "+error.Message;}};
            viewLog.Click+=(s,e)=>{try{Process.Start("notepad.exe",Installer.Quote(result.Log));}catch(Exception error){status.Text="Unable to open the log: "+error.Message;}};
            worker.WorkerReportsProgress=true;
            worker.DoWork+=(s,e)=>{object[] options=(object[])e.Argument;e.Result=Installer.Run((string)options[0],(string)options[1],(bool)options[2],(string[])options[3],(bool)options[4],(bool)options[5],(p,t)=>worker.ReportProgress(p,t));};
            worker.ProgressChanged+=(s,e)=>{status.Text=(string)e.UserState;if(e.ProgressPercentage>=70 && e.ProgressPercentage<95){progress.Style=ProgressBarStyle.Marquee;progress.MarqueeAnimationSpeed=30;}else{progress.Style=ProgressBarStyle.Continuous;progress.Value=Math.Min(100,e.ProgressPercentage);}};
            worker.RunWorkerCompleted+=(s,e)=>{
                running=false;close.Enabled=true;progress.Style=ProgressBarStyle.Continuous;
                result=e.Error==null?(SetupResult)e.Result:new SetupResult{Error=e.Error.Message};
                progress.Value=result.Passed?100:0;
                status.Text=result.Passed?(operation.SelectedIndex==1?"Uninstall complete. Independent data has been preserved. You may close this window.":operation.SelectedIndex==2?"Previous version restored. You may launch LIQUID-Agent or close this window.":"Installation complete. You may launch LIQUID-Agent or close this window."):("Operation not completed: "+result.Error);
                viewLog.Visible=result.Log!=null;viewLog.Enabled=result.Log!=null;launch.Visible=result.ApplicationReady && operation.SelectedIndex!=1;launch.Enabled=launch.Visible;
                parent.Enabled=browse.Enabled=operation.Enabled=!result.Passed;models.Enabled=desktopOption.Enabled=!result.Passed && operation.SelectedIndex==0;
                start.Visible=!result.Passed;start.Enabled=!result.Passed;start.Text="Retry";AcceptButton=result.Passed?null:start;
            };
            start.Click+=(s,e)=>{
                try {SetupPaths.FromParent(parent.Text);}catch(Exception error){status.Text=error.Message;return;}
                string actionName=operation.SelectedIndex==1?"uninstall":operation.SelectedIndex==2?"rollback":"install";
                string[] selected=actionName=="install"?models.CheckedIndices.Cast<int>().Select(i=>LocalModels.Catalog[i].Tag).ToArray():new string[0];
                bool isolated=Environment.GetEnvironmentVariable("LCRC_SETUP_TEST_NOPATH")=="1";
                bool desktop=desktopOption.Checked && !isolated;
                running=true;parent.Enabled=browse.Enabled=operation.Enabled=models.Enabled=desktopOption.Enabled=start.Enabled=close.Enabled=launch.Enabled=viewLog.Enabled=false;
                progress.Value=0;status.Text="Starting. Please keep this window open…";
                try {worker.RunWorkerAsync(new object[]{parent.Text,actionName,isolated,selected,!isolated,desktop});}
                catch(Exception error){running=false;parent.Enabled=browse.Enabled=operation.Enabled=start.Enabled=close.Enabled=true;models.Enabled=desktopOption.Enabled=operation.SelectedIndex==0;status.Text="Unable to start: "+error.Message;}
            };
        }
        void UpdatePreview() {try{SetupPaths p=SetupPaths.FromParent(parent.Text);preview.Text="Application: "+p.Prefix+"\nTemporary: "+p.Temp+"\nData: "+p.Data;}catch{preview.Text="Enter or browse to an installation parent folder on a local drive.";}}
    }

    internal static class Program {
        [STAThread] static int Main(string[] args) {
            try {
                if(args.Length>0) {
                    // A WinForms PE has no attached console. Write UTF-8 to its
                    // inherited pipes without invoking console-only code pages.
                    Console.SetOut(new StreamWriter(Console.OpenStandardOutput(),new UTF8Encoding(false)){AutoFlush=true});
                    Console.SetError(new StreamWriter(Console.OpenStandardError(),new UTF8Encoding(false)){AutoFlush=true});
                }
                // Process-local .NET file I/O; never change the system long-path policy.
                AppContext.SetSwitch("Switch.System.IO.UseLegacyPathHandling",false);
                AppContext.SetSwitch("Switch.System.IO.BlockLongPaths",false);
                if(args.Length==0) {Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);Application.Run(new SetupForm());return 0;}
                if(args.Length==1 && args[0]=="--verify") {Package.Verify();Console.WriteLine("Verified "+Package.ArchiveSha);return 0;}
                if(args.Length==1 && args[0]=="--list-models") {foreach(ModelOption model in LocalModels.Catalog)Console.WriteLine(model.Tag+" | "+model.Label);return 0;}
                if(args.Length>=1 && args[0]=="--validate-models") {LocalModels.ValidateTags(args.Skip(1).ToArray());return 0;}
                if(args.Length==2 && args[0]=="--validate-parent") {SetupPaths p=SetupPaths.FromParent(args[1]);Console.WriteLine(p.Prefix+"\n"+p.Temp+"\n"+p.Data);return 0;}
                if(args.Length>=2 && new string[]{"--install","--uninstall","--rollback"}.Contains(args[0])) {
                    bool noPath=false,shortcuts=false,desktop=false;List<string> selected=new List<string>();
                    for(int i=2;i<args.Length;i++) {
                        if(args[i]=="--no-path")noPath=true;
                        else if(args[i]=="--shortcut")shortcuts=true;
                        else if(args[i]=="--desktop-shortcut"){desktop=true;shortcuts=true;}
                        else if(args[i]=="--model" && i+1<args.Length)selected.Add(args[++i]);
                        else throw new IOException("Unknown or incomplete installer argument.");
                    }
                    if(args[0]!="--install" && selected.Count!=0)throw new IOException("Local model options are only available during installation.");
                    if(args[0]!="--install" && desktop)throw new IOException("Desktop shortcut options are only available during installation.");
                    SetupResult result=Installer.Run(args[1],args[0].Substring(2),noPath,selected.ToArray(),shortcuts,desktop,(p,t)=>Console.WriteLine(p+" "+t));
                    Console.WriteLine("LOG: "+result.Log);if(!result.Passed)Console.Error.WriteLine(result.Error);return result.Passed?0:1;
                }
                Console.Error.WriteLine("Usage: Setup.exe [--verify | --validate-parent DIR | --install DIR [--no-path] [--shortcut] [--desktop-shortcut] [--model TAG] | --uninstall DIR [--no-path] | --rollback DIR [--no-path]]");return 2;
            } catch(Exception error) {Console.Error.WriteLine(error.ToString());if(args.Length==0)MessageBox.Show(error.Message,"LIQUID-Agent",MessageBoxButtons.OK,MessageBoxIcon.Error);return 1;}
        }
    }
}
