// Graphical self-extracting portable installer. Accepted native payload is unchanged.
using System;
using System.Collections;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;

namespace Lcrc.LiquidPortable {
    internal static class Package {
        internal const string Version = "__VERSION__";
        internal const string Kit = "__KIT__";
        internal const string ArchiveSha = "__SHA__";
        internal const long ArchiveBytes = __BYTES__;
        internal const string NativeSha = "__NATIVE_SHA__";
        internal const string IconSha = "__ICON_SHA__";
        internal const string LauncherSha = "__LAUNCHER_SHA__";
        internal const string LogoSha = "__LOGO_SHA__";
        internal const string WordmarkSha = "__WORDMARK_SHA__";
        internal const string Footer = "LCRCSETUPZIP0001"; // exactly 16 ASCII bytes
        internal static string Self { get { return Assembly.GetExecutingAssembly().Location; } }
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
        internal static byte[] LauncherBytes() {
            using(Stream source=Assembly.GetExecutingAssembly().GetManifestResourceStream("Lcrc.Portable.Launcher.exe")) {
                if(source==null)throw new IOException("The embedded console launcher is missing.");
                using(MemoryStream buffer=new MemoryStream()) {source.CopyTo(buffer);byte[] bytes=buffer.ToArray();using(SHA256 hash=SHA256.Create())if(Hex(hash.ComputeHash(bytes))!=LauncherSha)throw new IOException("Console launcher integrity check failed.");return bytes;}
            }
        }
        internal static byte[] BrandBytes(string name,string expected) {
            using(Stream source=Assembly.GetExecutingAssembly().GetManifestResourceStream(name)) {
                if(source==null)throw new IOException("The original application branding resource is missing.");
                using(MemoryStream buffer=new MemoryStream()) {
                    source.CopyTo(buffer);byte[] bytes=buffer.ToArray();
                    using(SHA256 hash=SHA256.Create())if(Hex(hash.ComputeHash(bytes))!=expected)
                        throw new IOException("The original application branding integrity check failed.");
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
            IconBytes();LauncherBytes();BrandBytes("Lcrc.LiquidSetup.BrandLogo.png",LogoSha);BrandBytes("Lcrc.LiquidSetup.Wordmark.png",WordmarkSha);
            using (SliceStream stream = Open()) using (SHA256 hash = SHA256.Create()) {
                if (Hex(hash.ComputeHash(stream)) != ArchiveSha) throw new IOException("Package SHA-256 mismatch. Please obtain the original release again.");
            }
        }
        internal static string Hex(byte[] bytes) { return BitConverter.ToString(bytes).Replace("-", "").ToLowerInvariant(); }
        internal static string HashFile(string path) {
            using (FileStream file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete))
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
        [StructLayout(LayoutKind.Sequential)] internal struct FileTime {internal uint Low,High;}
        [DllImport("kernel32.dll", SetLastError=true)] static extern bool SetFileTime(SafeFileHandle handle,ref FileTime creation,IntPtr access,IntPtr write);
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
        internal static void RestoreMovedCreation(string path,EntryRecord record) {
            string expected=record.Identity,actual=Identity(path);if(actual==expected)return;
            string[] before=expected.Split(':'),after=actual.Split(':');
            if(before.Length!=4 || after.Length!=4 || !before.Take(3).SequenceEqual(after.Take(3)))
                throw new IOException("An owned application entity changed during component promotion; it was preserved: "+path);
            if(System.IO.Directory.Exists(path)!=record.Directory || (!record.Directory && (new FileInfo(path).Length!=record.Bytes || Package.HashFile(path)!=record.Sha)))
                throw new IOException("The moved application content changed; its timestamp and files were preserved: "+path);
            // NTFS file-system tunneling can retain the old destination name's
            // creation timestamp. Keep the strict original ledger identity after
            // verifying that volume, unique file ID and attributes are unchanged.
            ulong value=UInt64.Parse(before[3],System.Globalization.NumberStyles.HexNumber);
            FileTime creation=new FileTime {Low=(uint)value,High=(uint)(value>>32)};
            using(SafeFileHandle handle=CreateFileW(LongPath(path),0x100,7,IntPtr.Zero,3,0x02200000,IntPtr.Zero)) {
                if(handle.IsInvalid)throw new Win32Exception(Marshal.GetLastWin32Error(),"Owned creation timestamp could not be restored; the scene was preserved.");
                if(Identity(handle)!=actual || Identity(path)!=actual)throw new IOException("The moved application entity changed before timestamp restoration; it was preserved.");
                if(!SetFileTime(handle,ref creation,IntPtr.Zero,IntPtr.Zero))throw new Win32Exception(Marshal.GetLastWin32Error());
            }
            if(Identity(path)!=expected)throw new IOException("Owned component identity restoration was not confirmed; the scene was preserved.");
        }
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
            string prefix=Path.Combine(parent,"LIQUID-Agent");
            SetupPaths paths=new SetupPaths {Parent=parent,Prefix=prefix,Temp=Path.Combine(prefix,"Temp"),Data=Path.Combine(prefix,"Data")};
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
        internal Dictionary<string,EntryRecord> MoveRuntime(string source,string destination) {
            VerifyClosure();Native.Ordinary(destination);
            if(Native.Attributes(destination).HasValue)throw new IOException("An existing runtime destination was preserved.");
            string key=source.Substring(Root.Length+1).Replace('\\','/');
            Dictionary<string,EntryRecord> rows=expected.Where(p=>p.Key==key || p.Key.StartsWith(key+"/",StringComparison.OrdinalIgnoreCase)).ToDictionary(p=>p.Key==key?"":p.Key.Substring(key.Length+1),p=>p.Value,StringComparer.OrdinalIgnoreCase);
            if(!rows.ContainsKey("") || !rows[""].Directory)throw new IOException("The verified runtime root is missing.");
            for(int attempt=0;;attempt++) {
                VerifyClosure();if(Native.Attributes(destination).HasValue)throw new IOException("The runtime destination appeared; it was preserved.");
                try{Directory.Move(source,destination);break;}
                catch(IOException error){int code=error.HResult&65535;if(attempt>=3 || (code!=5 && code!=32 && code!=33))throw;Thread.Sleep(250*(1<<attempt));}
                catch(UnauthorizedAccessException error){int code=error.HResult&65535;if(attempt>=3 || code!=5)throw;Thread.Sleep(250*(1<<attempt));}
            }
            // The source has moved even if destination validation fails. Keep its original
            // rows for validation, but do not leave missing entries in the extraction ledger.
            foreach(string name in expected.Keys.Where(n=>n==key || n.StartsWith(key+"/",StringComparison.OrdinalIgnoreCase)).ToArray())expected.Remove(name);
            foreach(KeyValuePair<string,EntryRecord> row in rows){string path=row.Key==""?destination:Path.Combine(destination,row.Key.Replace('/','\\'));if(Native.Identity(path)!=row.Value.Identity || Directory.Exists(path)!=row.Value.Directory || (!row.Value.Directory && (new FileInfo(path).Length!=row.Value.Bytes || Package.HashFile(path)!=row.Value.Sha)))throw new IOException("Runtime identity changed during promotion; the scene was preserved.");}
            return rows;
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
            if(finished)return;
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
        public void Dispose() {if(!finished){try{Cleanup();}finally{held.Dispose();}}}
    }

    internal static class JsonData {
        internal static readonly JavaScriptSerializer Serializer=new JavaScriptSerializer {MaxJsonLength=64*1024*1024,RecursionLimit=100};
        internal static string Text(object value){return Serializer.Serialize(value);}
        internal static Dictionary<string,object> Read(string path){Native.Ordinary(path);Native.Identity(path);return Serializer.Deserialize<Dictionary<string,object>>(File.ReadAllText(path,Encoding.UTF8));}
        internal static string String(Dictionary<string,object> row,string key){object value;if(!row.TryGetValue(key,out value) || !(value is string))throw new IOException("Invalid installation metadata: "+key);return (string)value;}
        internal static bool Bool(Dictionary<string,object> row,string key){object value;if(!row.TryGetValue(key,out value) || !(value is bool))throw new IOException("Invalid installation metadata: "+key);return (bool)value;}
        internal static long Number(Dictionary<string,object> row,string key){object value;if(!row.TryGetValue(key,out value) || !(value is int || value is long))throw new IOException("Invalid installation number: "+key);return Convert.ToInt64(value);}
        internal static IList List(Dictionary<string,object> row,string key){object value;if(!row.TryGetValue(key,out value) || !(value is IList))throw new IOException("Invalid installation list: "+key);return (IList)value;}
        internal static bool Same(string first,string second){return System.String.Equals(first,second,StringComparison.OrdinalIgnoreCase);}
        internal static string HashText(string text){using(SHA256 hash=SHA256.Create())return Package.Hex(hash.ComputeHash(new UTF8Encoding(false).GetBytes(text)));}
    }

    internal sealed class AppLedger : IDisposable {
        internal string Root;readonly bool created,privateStorage;readonly SafeFileHandle held;readonly string identity;
        readonly Dictionary<string,string> storageIdentity=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        EntryRecord storageOwner;
        internal readonly Dictionary<string,EntryRecord> Entries=new Dictionary<string,EntryRecord>(StringComparer.OrdinalIgnoreCase);
        internal AppLedger(string root,bool fresh,bool storage=false){Root=root;created=fresh;privateStorage=storage;Native.Ordinary(root);if(fresh){if(!Native.CreateDirectoryW(Native.LongPath(root),IntPtr.Zero))throw new Win32Exception(Marshal.GetLastWin32Error());}held=Native.Hold(root);identity=Native.Identity(held);if(storage){foreach(string name in new string[]{"Data","Temp"}){string path=Path.Combine(root,name);if(System.IO.Directory.Exists(path))storageIdentity.Add(name,Native.Identity(path));}string marker=Path.Combine(root,StorageOwner.Name);if(File.Exists(marker))storageOwner=new EntryRecord {Directory=false,Identity=Native.Identity(marker),Bytes=new FileInfo(marker).Length,Sha=Package.HashFile(marker)};}}
        bool Private(string name){return privateStorage && (JsonData.Same(name,"Data") || JsonData.Same(name,"Temp") || JsonData.Same(name,StorageOwner.Name));}
        string Name(string path){string full=Path.GetFullPath(path);if(!full.StartsWith(Root+"\\",StringComparison.OrdinalIgnoreCase))throw new IOException("Application path escaped its chosen directory.");return full.Substring(Root.Length+1).Replace('\\','/');}
        internal void Record(string path,bool directory){string name=Name(path);Entries[name]=new EntryRecord {Directory=directory,Bytes=directory?0:new FileInfo(path).Length,Sha=directory?null:Package.HashFile(path),Identity=Native.Identity(path)};}
        internal void DirectoryAt(string path){if(JsonData.Same(path,Root))return;DirectoryAt(Path.GetDirectoryName(path));Native.Ordinary(path);if(!Native.Attributes(path).HasValue){if(!Native.CreateDirectoryW(Native.LongPath(path),IntPtr.Zero))throw new Win32Exception(Marshal.GetLastWin32Error());Record(path,true);}else if(!Directory.Exists(path))throw new IOException("A foreign file occupies an application directory.");}
        internal void Bytes(string path,byte[] bytes){DirectoryAt(Path.GetDirectoryName(path));if(Native.Attributes(path).HasValue)throw new IOException("An existing application file was preserved: "+path);using(FileStream stream=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None)){stream.Write(bytes,0,bytes.Length);stream.Flush(true);}Record(path,false);}
        internal void Text(string path,string text){Bytes(path,new UTF8Encoding(false).GetBytes(text));}
        internal void Adopt(string destination,Dictionary<string,EntryRecord> rows){foreach(KeyValuePair<string,EntryRecord> row in rows){string path=row.Key==""?destination:Path.Combine(destination,row.Key.Replace('/','\\'));Entries.Add(Name(path),row.Value);}}
        internal void Verify(){Native.Ordinary(Root);if(Native.Identity(held)!=identity || Native.Identity(Root)!=identity)throw new IOException("Application root identity changed; files were preserved.");foreach(KeyValuePair<string,string> storage in storageIdentity){string path=Path.Combine(Root,storage.Key);if(!System.IO.Directory.Exists(path) || Native.Identity(path)!=storage.Value)throw new IOException("Private storage directory identity changed; all program and data files were preserved: "+path);}if(storageOwner!=null){string marker=Path.Combine(Root,StorageOwner.Name);if(Native.Identity(marker)!=storageOwner.Identity || new FileInfo(marker).Length!=storageOwner.Bytes || Package.HashFile(marker)!=storageOwner.Sha)throw new IOException("Private storage ownership changed; all files were preserved.");}HashSet<string> seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);Stack<string> dirs=new Stack<string>();dirs.Push(Root);while(dirs.Count>0)foreach(string path in System.IO.Directory.EnumerateFileSystemEntries(dirs.Pop())){Native.Ordinary(path);string name=Name(path);if(Private(name)){if(JsonData.Same(name,StorageOwner.Name)){if(storageOwner==null)throw new IOException("Unrecognized storage ownership metadata was preserved.");}else if(!System.IO.Directory.Exists(path) || !storageIdentity.ContainsKey(name) || Native.Identity(path)!=storageIdentity[name])throw new IOException("Unrecognized private storage was preserved: "+path);continue;}EntryRecord row;if(!Entries.TryGetValue(name,out row) || !seen.Add(name) || Native.Identity(path)!=row.Identity || System.IO.Directory.Exists(path)!=row.Directory || (!row.Directory && (new FileInfo(path).Length!=row.Bytes || Package.HashFile(path)!=row.Sha)))throw new IOException("An unknown or edited application entry was preserved: "+path);if(row.Directory)dirs.Push(path);}if(seen.Count!=Entries.Count)throw new IOException("An application entry is missing; remaining files were preserved.");}
        internal object[] ReceiptEntries(){return Entries.OrderBy(p=>p.Key,StringComparer.OrdinalIgnoreCase).Select(p=>(object)new Dictionary<string,object>{{"path",p.Key},{"directory",p.Value.Directory},{"bytes",p.Value.Bytes},{"sha256",p.Value.Sha??""},{"identity",p.Value.Identity}}).ToArray();}
        internal void Load(IList records){foreach(object item in records){Dictionary<string,object> row=item as Dictionary<string,object>;if(row==null)throw new IOException("Invalid owned entry record.");string name=JsonData.String(row,"path");PortableInstaller.Relative(name);if(privateStorage && Private(name.Split('/')[0]))throw new IOException("An application receipt must never claim private Data or Temp files.");Entries.Add(name,new EntryRecord {Directory=JsonData.Bool(row,"directory"),Bytes=JsonData.Number(row,"bytes"),Sha=JsonData.String(row,"sha256"),Identity=JsonData.String(row,"identity")});}}
        // Move only owned top-level program components. The chosen installation,
        // Data and Temp roots keep their identities throughout install and update.
        void MoveComponent(AppLedger destination,string top){
            Verify();destination.Verify();RemovalLease.EnsureStopped(this);RemovalLease.EnsureStopped(destination);
            string source=Path.Combine(Root,top),target=Path.Combine(destination.Root,top);
            if(Native.Attributes(target).HasValue)throw new IOException("An unknown application destination was preserved: "+target);
            EntryRecord first=Entries[top];
            for(int attempt=0;;attempt++){
                Verify();destination.Verify();if(Native.Attributes(target).HasValue)throw new IOException("An application destination appeared; it was preserved: "+target);
                try{if(first.Directory)System.IO.Directory.Move(source,target);else File.Move(source,target);break;}
                catch(IOException error){int code=error.HResult&65535;if(attempt>=3 || (code!=5 && code!=32 && code!=33))throw;}
                catch(UnauthorizedAccessException error){if(attempt>=3 || (error.HResult&65535)!=5)throw;}
                Thread.Sleep(250*(1<<attempt));
            }
            string[] transferred=Entries.Keys.Where(n=>JsonData.Same(n,top) || n.StartsWith(top+"/",StringComparison.OrdinalIgnoreCase)).ToArray();
            foreach(string name in transferred){destination.Entries.Add(name,Entries[name]);Entries.Remove(name);}
            foreach(string name in transferred)Native.RestoreMovedCreation(Path.Combine(destination.Root,name.Replace('/','\\')),destination.Entries[name]);
            Verify();destination.Verify();
        }
        internal void TransferTo(AppLedger destination){
            Verify();destination.Verify();if(destination.Entries.Count!=0)throw new IOException("Owned application transfer requires an empty destination.");
            List<string> moved=new List<string>();
            try{foreach(string top in Entries.Keys.Select(n=>n.Split('/')[0]).Distinct(StringComparer.OrdinalIgnoreCase).OrderBy(n=>n,StringComparer.OrdinalIgnoreCase).ToArray()){moved.Add(top);MoveComponent(destination,top);}}
            catch(Exception primary){try{foreach(string top in moved.AsEnumerable().Reverse().Where(n=>destination.Entries.ContainsKey(n)))destination.MoveComponent(this,top);Verify();destination.Verify();}catch(Exception recovery){throw new IOException("Owned component promotion failed; recovery was not confirmed. Both application scenes and private data were preserved. "+primary.Message+" | "+recovery.Message,primary);}throw;}
        }
        internal void Rebase(string destination){Native.Ordinary(destination);if(Native.Identity(destination)!=identity)throw new IOException("The application directory identity changed during promotion; files were preserved.");Root=destination;Verify();}
        internal void Delete(RemovalLease removal=null){Verify();foreach(KeyValuePair<string,EntryRecord> row in Entries.Where(p=>!p.Value.Directory).OrderBy(p=>p.Key)){string path=Path.Combine(Root,row.Key.Replace('/','\\'));if(Native.Identity(path)!=row.Value.Identity || Package.HashFile(path)!=row.Value.Sha)throw new IOException("Application file changed before removal; it was preserved.");File.Delete(path);if(removal!=null)removal.Release(path);}foreach(KeyValuePair<string,EntryRecord> row in Entries.Where(p=>p.Value.Directory).OrderByDescending(p=>p.Key.Length)){string path=Path.Combine(Root,row.Key.Replace('/','\\'));if(Native.Identity(path)!=row.Value.Identity)throw new IOException("Application directory changed before removal; it was preserved.");System.IO.Directory.Delete(path,false);}held.Dispose();if(created)System.IO.Directory.Delete(Root,false);}
        public void Dispose(){held.Dispose();}
    }

    internal static class StorageOwner {
        internal const string Name=".liquid-agent-storage.json";
        internal static bool Exists(SetupPaths paths){return Native.Attributes(Path.Combine(paths.Prefix,Name)).HasValue;}
        internal static void Validate(SetupPaths paths,bool allowMissing=false){
            string marker=Path.Combine(paths.Prefix,Name);Native.Ordinary(marker);string markerIdentity=Native.Identity(marker);Dictionary<string,object> row;
            using(StreamReader reader=new StreamReader(new FileStream(marker,FileMode.Open,FileAccess.Read,FileShare.Read|FileShare.Delete),Encoding.UTF8))row=JsonData.Serializer.Deserialize<Dictionary<string,object>>(reader.ReadToEnd());
            if(Native.Identity(marker)!=markerIdentity)throw new IOException("The retained storage ownership entity changed; all files were preserved.");
            string checksum=JsonData.String(row,"sha256");row.Remove("sha256");
            if(JsonData.HashText(JsonData.Text(row))!=checksum || JsonData.Number(row,"schema_version")!=1 ||
                JsonData.String(row,"product")!="ai.lcrc.liquid-agent.storage" || JsonData.String(row,"storage_layout")!="nested" ||
                !Regex.IsMatch(JsonData.String(row,"installation_id"),"^[0-9a-f]{32}$"))throw new IOException("The retained storage ownership record changed; all files were preserved.");
            foreach(KeyValuePair<string,string> item in new Dictionary<string,string>{{"prefix",paths.Prefix},{"data",paths.Data},{"temp",paths.Temp}})
                if(!JsonData.Same(JsonData.String(row,item.Key+"_directory"),item.Value) || (!allowMissing || item.Key=="prefix" || Native.Attributes(item.Value).HasValue) && JsonData.String(row,item.Key+"_identity")!=Native.Identity(item.Value))
                    throw new IOException("The retained storage path or identity changed; all files were preserved: "+item.Value);
        }
        internal static void Ensure(SetupPaths paths){
            if(Exists(paths)){Validate(paths);return;}
            Dictionary<string,object> row=new Dictionary<string,object>{{"schema_version",1},{"product","ai.lcrc.liquid-agent.storage"},{"storage_layout","nested"},{"installation_id",Guid.NewGuid().ToString("N")}};
            foreach(KeyValuePair<string,string> item in new Dictionary<string,string>{{"prefix",paths.Prefix},{"data",paths.Data},{"temp",paths.Temp}}){row.Add(item.Key+"_directory",item.Value);row.Add(item.Key+"_identity",Native.Identity(item.Value));}
            row.Add("sha256",JsonData.HashText(JsonData.Text(row)));
            using(FileStream file=new FileStream(Path.Combine(paths.Prefix,Name),FileMode.CreateNew,FileAccess.Write,FileShare.None)){byte[] bytes=new UTF8Encoding(false).GetBytes(JsonData.Text(row)+"\n");file.Write(bytes,0,bytes.Length);file.Flush(true);}
            Validate(paths);
        }
    }

    internal sealed class PrivateRemoval : IDisposable {
        readonly SetupPaths paths;readonly string logPath,rootIdentity;
        readonly SafeFileHandle rootHandle;
        readonly Dictionary<string,EntryRecord> entries=new Dictionary<string,EntryRecord>(StringComparer.OrdinalIgnoreCase);
        readonly Dictionary<string,SafeFileHandle> handles=new Dictionary<string,SafeFileHandle>(StringComparer.OrdinalIgnoreCase);
        bool sealedLog,removed;
        internal PrivateRemoval(SetupPaths selected,string log){
            paths=selected;logPath=log==null?null:Path.GetFullPath(log);StorageOwner.Validate(paths,true);
            rootHandle=Native.CreateFileW(Native.LongPath(paths.Prefix),0x10080,7,IntPtr.Zero,3,0x02200000,IntPtr.Zero);
            if(rootHandle.IsInvalid){int error=Marshal.GetLastWin32Error();rootHandle.Dispose();throw new Win32Exception(error,"The selected installation container cannot be deleted. No application files or PATH were removed.");}
            rootIdentity=Native.Identity(rootHandle);
            try{
                Add(Path.Combine(paths.Prefix,StorageOwner.Name));
                Stack<string> directories=new Stack<string>();foreach(string root in new string[]{paths.Data,paths.Temp})if(Directory.Exists(root)){Add(root);directories.Push(root);}
                while(directories.Count>0)foreach(string path in Directory.EnumerateFileSystemEntries(directories.Pop())){Add(path);if(Directory.Exists(path))directories.Push(path);}
                Verify();
            }catch{Dispose();throw;}
        }
        void Add(string path){
            Native.Ordinary(path);bool directory=Directory.Exists(path),ownLog=JsonData.Same(path,logPath);
            SafeFileHandle hold=Native.CreateFileW(Native.LongPath(path),ownLog?0x80u:0x10080u,directory || ownLog?7u:5u,IntPtr.Zero,3,0x02200000,IntPtr.Zero);
            if(hold.IsInvalid){int error=Marshal.GetLastWin32Error();hold.Dispose();throw new Win32Exception(error,"Data or Temp is in use or cannot be deleted. No application files or PATH were removed.");}
            handles.Add(path,hold);string identity=Native.Identity(hold);
            if(Native.Identity(path)!=identity)throw new IOException("Private storage changed during complete uninstall preflight; all files were preserved.");
            entries.Add(path,new EntryRecord {Directory=directory,Identity=identity,Bytes=directory || ownLog?0:new FileInfo(path).Length,Sha=directory || ownLog?null:Package.HashFile(path)});
        }
        void Verify(){
            Native.Ordinary(paths.Prefix);if(Native.Identity(rootHandle)!=rootIdentity || Native.Identity(paths.Prefix)!=rootIdentity)throw new IOException("The selected installation container changed; remaining files were preserved.");
            HashSet<string> actual=new HashSet<string>(StringComparer.OrdinalIgnoreCase);actual.Add(Path.Combine(paths.Prefix,StorageOwner.Name));
            Stack<string> directories=new Stack<string>();foreach(string root in new string[]{paths.Data,paths.Temp})if(Native.Attributes(root).HasValue){actual.Add(root);if(Directory.Exists(root))directories.Push(root);}
            while(directories.Count>0)foreach(string path in Directory.EnumerateFileSystemEntries(directories.Pop())){Native.Ordinary(path);actual.Add(path);if(Directory.Exists(path))directories.Push(path);}
            if(actual.Count!=entries.Count || actual.Any(p=>!entries.ContainsKey(p)))throw new IOException("Data or Temp gained an unknown entry; complete uninstall stopped and remaining files were preserved.");
            foreach(KeyValuePair<string,EntryRecord> item in entries){EntryRecord row=item.Value;string path=item.Key;
                if(Native.Identity(handles[path])!=row.Identity || Native.Identity(path)!=row.Identity || Directory.Exists(path)!=row.Directory ||
                    (!row.Directory && (!JsonData.Same(path,logPath) || sealedLog) && (new FileInfo(path).Length!=row.Bytes || Package.HashFile(path)!=row.Sha)))
                    throw new IOException("A private storage entry changed; complete uninstall stopped and remaining files were preserved: "+path);
            }
        }
        internal void Complete(){
            if(removed)throw new IOException("Complete uninstall was already finalized.");
            if(logPath!=null){
                EntryRecord log=entries[logPath];if(Native.Identity(logPath)!=log.Identity)throw new IOException("The setup log identity changed; remaining files were preserved.");
                SafeFileHandle logRemoval=Native.CreateFileW(Native.LongPath(logPath),0x10080,5,IntPtr.Zero,3,0x02200000,IntPtr.Zero);
                if(logRemoval.IsInvalid){int error=Marshal.GetLastWin32Error();logRemoval.Dispose();throw new Win32Exception(error,"The closed setup log cannot be removed; all private storage was preserved.");}
                if(Native.Identity(logRemoval)!=log.Identity || Native.Identity(logPath)!=log.Identity){logRemoval.Dispose();throw new IOException("The closed setup log identity changed; all private storage was preserved.");}
                handles[logPath].Dispose();handles[logPath]=logRemoval;
                log.Bytes=new FileInfo(logPath).Length;log.Sha=Package.HashFile(logPath);
            }
            sealedLog=true;Verify();StorageOwner.Validate(paths,true);
            if(Directory.EnumerateFileSystemEntries(paths.Prefix).Any(p=>!JsonData.Same(p,paths.Data) && !JsonData.Same(p,paths.Temp) && !JsonData.Same(Path.GetFileName(p),StorageOwner.Name)))
                throw new IOException("An unknown application entry remains; complete uninstall preserved the container and private data.");
            string markerPath=Path.Combine(paths.Prefix,StorageOwner.Name);
            foreach(KeyValuePair<string,EntryRecord> item in entries.Where(p=>!p.Value.Directory && !JsonData.Same(p.Key,markerPath)).OrderBy(p=>JsonData.Same(p.Key,logPath)?1:0).ThenBy(p=>p.Key,StringComparer.OrdinalIgnoreCase)){
                string path=item.Key;EntryRecord row=item.Value;
                if(Native.Identity(path)!=row.Identity || new FileInfo(path).Length!=row.Bytes || Package.HashFile(path)!=row.Sha)throw new IOException("A private file changed before removal; it was preserved: "+path);
                File.Delete(path);handles[path].Dispose();handles.Remove(path);
            }
            foreach(KeyValuePair<string,EntryRecord> item in entries.Where(p=>p.Value.Directory).OrderByDescending(p=>p.Key.Length)){
                if(Native.Identity(item.Key)!=item.Value.Identity || Directory.EnumerateFileSystemEntries(item.Key).Any())throw new IOException("A private directory changed before removal; it was preserved: "+item.Key);
                handles[item.Key].Dispose();handles.Remove(item.Key);Directory.Delete(item.Key,false);
            }
            EntryRecord marker=entries[markerPath];if(Native.Identity(markerPath)!=marker.Identity || Package.HashFile(markerPath)!=marker.Sha)throw new IOException("Retained storage ownership changed before final removal; it was preserved.");
            File.Delete(markerPath);handles[markerPath].Dispose();handles.Remove(markerPath);
            if(Native.Identity(paths.Prefix)!=rootIdentity || Directory.EnumerateFileSystemEntries(paths.Prefix).Any())throw new IOException("The installation container changed before final removal; it was preserved.");
            rootHandle.Dispose();Directory.Delete(paths.Prefix,false);removed=true;
        }
        public void Dispose(){foreach(SafeFileHandle handle in handles.Values)handle.Dispose();handles.Clear();if(rootHandle!=null)rootHandle.Dispose();}
    }

    internal sealed class RemovalLease : IDisposable {
        readonly Dictionary<string,SafeFileHandle> handles=new Dictionary<string,SafeFileHandle>(StringComparer.OrdinalIgnoreCase);
        [DllImport("kernel32.dll",SetLastError=true)] static extern IntPtr OpenProcess(uint access,bool inherit,uint pid);
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool QueryFullProcessImageNameW(IntPtr process,uint flags,StringBuilder path,ref uint size);
        [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
        internal static void EnsureStopped(AppLedger ledger,params string[] aliases) {
            string[] roots=(new string[]{ledger.Root}).Concat(aliases).ToArray();
            foreach(Process process in Process.GetProcesses()) using(process) {
                IntPtr handle=OpenProcess(0x1000,false,(uint)process.Id);if(handle==IntPtr.Zero)continue;
                try {
                    StringBuilder path=new StringBuilder(32768);uint size=32768;
                    if(QueryFullProcessImageNameW(handle,0,path,ref size) && roots.Any(root=>path.ToString().StartsWith(root+"\\",StringComparison.OrdinalIgnoreCase)))
                        throw new IOException("Close the running LIQUID-Agent application before changing its installation. No PATH or application files were removed.");
                }finally{CloseHandle(handle);}
            }
        }
        internal RemovalLease(AppLedger ledger) {Acquire(ledger);}
        internal void Acquire(AppLedger ledger,params string[] aliases) {
            try {
                ledger.Verify();
                EnsureStopped(ledger,aliases);
                foreach(KeyValuePair<string,EntryRecord> row in ledger.Entries.Where(p=>!p.Value.Directory)) {
                    string path=Path.Combine(ledger.Root,row.Key.Replace('/','\\'));Native.Ordinary(path);
                    SafeFileHandle handle=Native.CreateFileW(Native.LongPath(path),0x10080,5,IntPtr.Zero,3,0x02200000,IntPtr.Zero);
                    if(handle.IsInvalid){int error=Marshal.GetLastWin32Error();handle.Dispose();throw new Win32Exception(error,"An application file is in use or cannot be removed. Close the application; all files and PATH were preserved.");}
                    handles.Add(path,handle);if(Native.Identity(handle)!=row.Value.Identity || Native.Identity(path)!=row.Value.Identity)throw new IOException("An application entry changed before uninstall; it was preserved.");
                }
                ledger.Verify();
            }catch{Dispose();throw;}
        }
        internal void Release(string path){SafeFileHandle handle;if(handles.TryGetValue(path,out handle)){handle.Dispose();handles.Remove(path);}}
        internal void Rebase(string oldRoot,string newRoot){foreach(string oldPath in handles.Keys.ToArray()){SafeFileHandle handle=handles[oldPath];handles.Remove(oldPath);handles.Add(newRoot+oldPath.Substring(oldRoot.Length),handle);}}
        public void Dispose(){foreach(SafeFileHandle handle in handles.Values)handle.Dispose();handles.Clear();}
    }

    internal sealed class UserPath {
        internal bool BeforeExists,Added,Applied;internal string Before,After,Name="Path";internal RegistryValueKind Kind;
        [DllImport("user32.dll",CharSet=CharSet.Unicode,SetLastError=true)]static extern IntPtr SendMessageTimeout(IntPtr window,uint message,UIntPtr wparam,string value,uint flags,uint timeout,out UIntPtr result);
        static void Broadcast(){UIntPtr result;SendMessageTimeout(new IntPtr(0xffff),0x1a,UIntPtr.Zero,"Environment",2,1000,out result);}
        static RegistryKey Key(){RegistryKey key=Registry.CurrentUser.OpenSubKey("Environment",true);if(key==null)throw new IOException("The current-user Environment registry key is unavailable.");return key;}
        static string Normalize(string value){try{return Environment.ExpandEnvironmentVariables(value.Trim().Trim('"')).TrimEnd('\\','/');}catch{return value;}}
        internal static UserPath Read(){using(RegistryKey key=Key()){string name=key.GetValueNames().FirstOrDefault(n=>String.Equals(n,"Path",StringComparison.OrdinalIgnoreCase));if(name==null)return new UserPath {BeforeExists=false,Before="",Kind=RegistryValueKind.ExpandString};RegistryValueKind kind=key.GetValueKind(name);if(kind!=RegistryValueKind.String && kind!=RegistryValueKind.ExpandString)throw new IOException("The existing user PATH has an unsupported value kind and was preserved.");object value=key.GetValue(name,null,RegistryValueOptions.DoNotExpandEnvironmentNames);if(!(value is string))throw new IOException("The existing user PATH value was preserved.");return new UserPath {BeforeExists=true,Before=(string)value,Kind=kind,Name=name};}}
        internal void PlanAdd(string target){Added=!Before.Split(';').Any(s=>JsonData.Same(Normalize(s),Normalize(target)));After=Added?(Before.Length==0?target:Before.EndsWith(";",StringComparison.Ordinal)?Before+target:Before+";"+target):Before;}
        internal void Apply(){if(!Added)return;UserPath current=Read();if(current.BeforeExists!=BeforeExists || current.Kind!=Kind || current.Before!=Before)throw new IOException("User PATH changed during installation; the newer value was preserved.");using(RegistryKey key=Key())key.SetValue(Name,After,Kind);Applied=true;UserPath check=Read();if(!check.BeforeExists || check.Kind!=Kind || check.Before!=After)throw new IOException("The user PATH update was not confirmed.");Broadcast();}
        internal Dictionary<string,object> Record(){return new Dictionary<string,object>{{"path_added",Added},{"path_before_exists",BeforeExists},{"path_before_raw",Before},{"path_after_raw",After??Before},{"path_value_kind",(int)Kind},{"path_value_name",Name}};}
        internal static void Remove(Dictionary<string,object> receipt,string target){if(!JsonData.Bool(receipt,"path_added"))return;UserPath current=Read();string after=JsonData.String(receipt,"path_after_raw");bool beforeExists=JsonData.Bool(receipt,"path_before_exists");string before=JsonData.String(receipt,"path_before_raw");RegistryValueKind oldKind=(RegistryValueKind)JsonData.Number(receipt,"path_value_kind");if(oldKind!=RegistryValueKind.String && oldKind!=RegistryValueKind.ExpandString)throw new IOException("The saved PATH kind is invalid.");string[] parts=current.Before.Split(';');int[] own=parts.Select((value,index)=>new {value,index}).Where(p=>JsonData.Same(p.value,target)).Select(p=>p.index).ToArray();if(own.Length>1)throw new IOException("Duplicate launcher PATH entries have ambiguous ownership; user PATH was preserved.");if(own.Length==0)return;using(RegistryKey key=Key()){UserPath check=Read();if(check.BeforeExists!=current.BeforeExists || check.Kind!=current.Kind || check.Before!=current.Before)throw new IOException("User PATH changed before removal; it was preserved.");if(current.Before==after && current.Kind==oldKind){if(beforeExists)key.SetValue(current.Name,before,oldKind);else key.DeleteValue(current.Name,false);}else key.SetValue(current.Name,String.Join(";",parts.Where((p,i)=>i!=own[0])),current.Kind);}Broadcast();}
    }

    internal static class PortableInstaller {
        internal static string Relative(string value) {
            if(String.IsNullOrEmpty(value) || value.StartsWith("/") || value.Contains("\\") || value.Contains(":") ||
                value.Any(c=>c<32) || value.Split('/').Any(p=>String.IsNullOrEmpty(p) || SetupPaths.BadPart(p)))
                throw new IOException("Unsafe relative application path.");
            return value;
        }
        static bool Sha(string value) { return Regex.IsMatch(value,"^[a-f0-9]{64}$"); }
        static Dictionary<string,object> Manifest(string path,bool current) {
            Dictionary<string,object> row=JsonData.Read(path);
            string version=JsonData.String(row,"version"),build=JsonData.String(row,"build_id");
            if(JsonData.Number(row,"schema_version")!=1 || JsonData.String(row,"package_id")!="ai.lcrc.liquid-agent.native" ||
                JsonData.String(row,"platform")!="windows-x64" || !Regex.IsMatch(version,@"^[A-Za-z0-9][A-Za-z0-9._+-]*$") ||
                !Regex.IsMatch(build,"^v"+Regex.Escape(version)+"-[0-9a-f]{16}$") || (current && version!=Package.Version))
                throw new IOException("The native manifest identity is invalid.");
            JsonData.List(row,"files");return row;
        }
        static void Payload(string runtime,Dictionary<string,object> manifest) {
            Native.Ordinary(runtime);Dictionary<string,object> expected=new Dictionary<string,object>(StringComparer.OrdinalIgnoreCase);
            foreach(object item in JsonData.List(manifest,"files")) {
                Dictionary<string,object> row=item as Dictionary<string,object>;
                if(row==null)throw new IOException("Invalid native manifest file.");
                string name=Relative(JsonData.String(row,"path"));
                if(expected.ContainsKey(name) || !Sha(JsonData.String(row,"sha256")))throw new IOException("Ambiguous or invalid native manifest paths.");
                expected.Add(name,row);
            }
            Stack<string> dirs=new Stack<string>();dirs.Push(runtime);int count=0;
            while(dirs.Count>0)foreach(string path in Directory.EnumerateFileSystemEntries(dirs.Pop())) {
                Native.Ordinary(path);
                if(Directory.Exists(path)){dirs.Push(path);continue;}
                string name=path.Substring(runtime.Length+1).Replace('\\','/');object item;
                if(!expected.TryGetValue(name,out item))throw new IOException("An unknown native runtime file was preserved: "+path);
                Dictionary<string,object> row=(Dictionary<string,object>)item;Native.Identity(path);
                if(new FileInfo(path).Length!=JsonData.Number(row,"bytes") || Package.HashFile(path)!=JsonData.String(row,"sha256"))
                    throw new IOException("Native payload verification failed: "+name);
                count++;
            }
            if(count!=expected.Count)throw new IOException("The native runtime is incomplete.");
        }
        internal static string Quote(string arg) {
            StringBuilder result=new StringBuilder("\"");int slashes=0;
            foreach(char ch in arg) {
                if(ch=='\\'){slashes++;continue;}
                if(ch=='"'){result.Append('\\',slashes*2+1);result.Append(ch);slashes=0;continue;}
                result.Append('\\',slashes);slashes=0;result.Append(ch);
            }
            result.Append('\\',slashes*2);result.Append('"');return result.ToString();
        }
        internal static ProcessStartInfo NativeStart(string runtime,SetupPaths paths,string[] args) {
            string executable=Path.Combine(runtime,@"native\liquid-agent.exe");Native.Ordinary(executable);
            if(Package.HashFile(executable)!=Package.NativeSha)throw new IOException("The current package's native executable changed.");
            ProcessStartInfo info=new ProcessStartInfo(executable,String.Join(" ",args.Select(Quote)));
            info.UseShellExecute=false;info.CreateNoWindow=true;
            info.RedirectStandardInput=info.RedirectStandardOutput=info.RedirectStandardError=true;
            info.StandardOutputEncoding=info.StandardErrorEncoding=new UTF8Encoding(false);info.WorkingDirectory=paths.Data;
            info.EnvironmentVariables["LIQUID_AGENT_RESOURCE_ROOT"]=runtime;
            info.EnvironmentVariables["LIQUID_AGENT_PACKAGED_ROOT"]=runtime;
            info.EnvironmentVariables["LIQUID_AGENT_PACKAGED"]="1";
            info.EnvironmentVariables["LIQUID_AGENT_USER_DATA_DIR"]=paths.Data;
            info.EnvironmentVariables["LIQUIDBIOPSY_CONFIG_DIR"]=paths.Data;
            info.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"]="1";
            info.EnvironmentVariables["PYTHONIOENCODING"]="utf-8";
            info.EnvironmentVariables["PYTHONUNBUFFERED"]="1";
            info.EnvironmentVariables["MPLCONFIGDIR"]=Path.Combine(paths.Temp,"matplotlib-cache");
            foreach(string name in new string[]{"TEMP","TMP","TMPDIR"})info.EnvironmentVariables[name]=paths.Temp;
            return info;
        }
        internal static string NativeCommand(string runtime,SetupPaths paths,string[] args,StreamWriter log) {
            ProcessStartInfo info=NativeStart(runtime,paths,args);StringBuilder output=new StringBuilder();object sync=new object();
            using(Process process=new Process()) {
                process.StartInfo=info;
                process.OutputDataReceived+=(s,e)=>{if(e.Data!=null)lock(sync){output.AppendLine(e.Data);log.WriteLine(e.Data);log.Flush();}};
                process.ErrorDataReceived+=(s,e)=>{if(e.Data!=null)lock(sync){log.WriteLine("STDERR: "+e.Data);log.Flush();}};
                if(!process.Start())throw new IOException("Unable to start the verified native application.");
                process.StandardInput.Close();process.BeginOutputReadLine();process.BeginErrorReadLine();process.WaitForExit();
                log.WriteLine("Direct native command "+String.Join(" ",args)+" exit code: "+process.ExitCode);
                if(process.ExitCode!=0)throw new IOException("The native command did not finish. Application data was preserved; see the installation log.");
            }
            return output.ToString();
        }
        static void SelfCheck(string runtime,SetupPaths paths,StreamWriter log) {
            Dictionary<string,object> doctor=JsonData.Serializer.Deserialize<Dictionary<string,object>>(NativeCommand(runtime,paths,new string[]{"--self-check"},log));
            if(JsonData.String(doctor,"status")!="ok" || !JsonData.Same(JsonData.String(doctor,"resource_root"),runtime))
                throw new IOException("Native readiness was not confirmed.");
        }
        static string ReceiptPath(SetupPaths paths){return Path.Combine(paths.Prefix,".liquid-agent-portable.json");}
        static Dictionary<string,object> Existing(SetupPaths paths,out AppLedger ledger,bool missingStorage=false) {
            ledger=null;if(!Directory.Exists(paths.Prefix))return null;
            if(StorageOwner.Exists(paths))StorageOwner.Validate(paths,missingStorage);
            if(!Directory.EnumerateFileSystemEntries(paths.Prefix).Any(p=>!JsonData.Same(Path.GetFileName(p),"Data") && !JsonData.Same(Path.GetFileName(p),"Temp") && !JsonData.Same(Path.GetFileName(p),StorageOwner.Name))){ledger=new AppLedger(paths.Prefix,false,true);ledger.Verify();return null;}
            string receiptPath=ReceiptPath(paths);Native.Identity(receiptPath);Dictionary<string,object> row=JsonData.Read(receiptPath);
            string checksum=JsonData.String(row,"receipt_sha256");row.Remove("receipt_sha256");
            if(!Sha(checksum) || JsonData.HashText(JsonData.Text(row))!=checksum)
                throw new IOException("The installation receipt was edited; all application files were preserved.");
            row.Add("receipt_sha256",checksum);
            if(JsonData.Number(row,"schema_version")==1 && JsonData.String(row,"product")=="ai.lcrc.liquid-agent.portable")
                throw new IOException("This installation uses the previous separate Data/Temp layout. Use its original installer to uninstall the application first, keeping data and models. This installer will not move or remove the previous data at "+JsonData.String(row,"data_directory")+". Keep the old data unchanged. Migration requires separate validation of saved storage and model path bindings; this installer does not migrate them automatically.");
            if(missingStorage && (!Directory.Exists(paths.Data) || !Directory.Exists(paths.Temp)))throw new IOException("A storage directory is missing while application files remain. All remaining files were preserved. Complete removal of missing storage is allowed only for an already uninstalled owned container.");
            string build=JsonData.String(row,"build_id"),nonce=JsonData.String(row,"nonce");
            if(JsonData.Number(row,"schema_version")!=2 || JsonData.String(row,"storage_layout")!="nested" || JsonData.String(row,"product")!="ai.lcrc.liquid-agent.portable" ||
                !JsonData.Same(JsonData.String(row,"prefix"),paths.Prefix) || !JsonData.Same(JsonData.String(row,"data_directory"),paths.Data) ||
                !JsonData.Same(JsonData.String(row,"temp_directory"),paths.Temp) || !Regex.IsMatch(build,@"^[A-Za-z0-9][A-Za-z0-9._+-]*$") ||
                !Regex.IsMatch(nonce,"^[0-9a-f]{32}$") || !Sha(JsonData.String(row,"native_sha256")) ||
                !Sha(JsonData.String(row,"launcher_sha256")) || !Sha(JsonData.String(row,"manifest_sha256")) || !Sha(JsonData.String(row,"archive_sha256")))
                throw new IOException("The existing directory is not a coherent owned installation; all files were preserved.");
            if(!StorageOwner.Exists(paths))throw new IOException("The nested storage ownership record is missing; all application and data files were preserved.");
            AppLedger candidate=new AppLedger(paths.Prefix,false,true);
            try {
                candidate.Load(JsonData.List(row,"entries"));candidate.Record(receiptPath,false);candidate.Verify();
                string managed=Path.Combine(paths.Prefix,@"share\liquid-agent"),versionRoot=Path.Combine(managed,@"versions\"+build);
                if(File.ReadAllText(Path.Combine(managed,"current-version.txt")).Trim()!=build ||
                    !JsonData.Same(File.ReadAllText(Path.Combine(managed,"data-directory.txt")).Trim(),paths.Data))
                    throw new IOException("The existing runtime or independent data selection changed; it was preserved.");
                string manifestPath=Path.Combine(versionRoot,"payload-manifest.json");
                Dictionary<string,object> manifest=Manifest(manifestPath,false);
                if(JsonData.String(manifest,"build_id")!=build || Package.HashFile(manifestPath)!=JsonData.String(row,"manifest_sha256") ||
                    Package.HashFile(Path.Combine(versionRoot,@"runtime\native\liquid-agent.exe"))!=JsonData.String(row,"native_sha256") ||
                    Package.HashFile(Path.Combine(paths.Prefix,"liquid-agent.exe"))!=JsonData.String(row,"launcher_sha256"))
                    throw new IOException("The previous release binding changed; all application files were preserved.");
                Payload(Path.Combine(versionRoot,"runtime"),manifest);
                Dictionary<string,object> owner=JsonData.Read(Path.Combine(managed,".liquid-agent-owner.json"));
                Dictionary<string,object> versionOwner=JsonData.Read(Path.Combine(versionRoot,".liquid-agent-version-owner.json"));
                if(JsonData.Number(owner,"schema_version")!=1 || JsonData.String(owner,"owner")!="ai.lcrc.liquid-agent.native" ||
                    JsonData.String(owner,"nonce")!=nonce || !JsonData.Same(JsonData.String(owner,"prefix"),paths.Prefix) ||
                    JsonData.String(owner,"platform")!="windows-x64" ||
                    JsonData.String(owner,"launcher_sha256")!=Package.HashFile(Path.Combine(managed,"launch.ps1")) ||
                    JsonData.String(owner,"shim_sha256")!=Package.HashFile(Path.Combine(paths.Prefix,@"bin\liquid-agent.cmd")) ||
                    JsonData.String(versionOwner,"package_id")!="ai.lcrc.liquid-agent.native" ||
                    JsonData.String(versionOwner,"installation_nonce")!=nonce || JsonData.String(versionOwner,"build_id")!=build ||
                    JsonData.String(versionOwner,"platform")!="windows-x64" ||
                    JsonData.String(versionOwner,"manifest_sha256")!=JsonData.String(row,"manifest_sha256"))
                    throw new IOException("The previous ownership records changed; all application files were preserved.");
                JsonData.Bool(row,"path_added");JsonData.Bool(row,"path_before_exists");JsonData.String(row,"path_before_raw");
                JsonData.String(row,"path_after_raw");JsonData.Number(row,"path_value_kind");JsonData.String(row,"path_value_name");
                ledger=candidate;return row;
            }catch{candidate.Dispose();throw;}
        }
        internal static void Preflight(SetupPaths paths,bool uninstall,bool complete){AppLedger ledger;Dictionary<string,object> receipt=Existing(paths,out ledger,complete);using(ledger){if(uninstall && receipt==null && (!complete || ledger==null || !StorageOwner.Exists(paths)))throw new IOException("An owned installation or retained storage was not found; all files were preserved.");}}
        static Dictionary<string,object> CoreOwner(SetupPaths paths,string nonce,string launcherSha,string shimSha) {
            return new Dictionary<string,object>{{"schema_version",1},{"owner","ai.lcrc.liquid-agent.native"},{"nonce",nonce},
                {"prefix",paths.Prefix},{"platform","windows-x64"},{"launcher_sha256",launcherSha},{"shim_sha256",shimSha},{"path_added",false}};
        }
        static string Shim(string nonce,bool root){return "@echo off\r\nREM LIQUID-AGENT-SHIM "+nonce+"\r\n\"%~dp0"+(root?"":"..\\")+"liquid-agent.exe\" %*\r\n";}
        static void SaveReceipt(AppLedger ledger,Dictionary<string,object> row) {
            row["entries"]=ledger.ReceiptEntries();row.Remove("receipt_sha256");row["receipt_sha256"]=JsonData.HashText(JsonData.Text(row));
            ledger.Text(Path.Combine(ledger.Root,".liquid-agent-portable.json"),JsonData.Text(row)+"\n");
        }
        static Dictionary<string,object> PathRecord(UserPath planned,Dictionary<string,object> prior,bool noPath) {
            if(prior!=null && JsonData.Bool(prior,"path_added") && (noPath || !planned.Added)) {
                return new Dictionary<string,object>(prior.Where(p=>p.Key.StartsWith("path_",StringComparison.Ordinal)).ToDictionary(p=>p.Key,p=>p.Value));
            }
            return planned.Record();
        }
        static void MoveDirectory(string source,string destination,Action guard) {
            for(int attempt=0;;attempt++) {
                Native.Ordinary(source);Native.Ordinary(destination);guard();
                if(Native.Attributes(destination).HasValue)throw new IOException("A directory appeared before application promotion; it was preserved: "+destination);
                try{Directory.Move(source,destination);return;}
                catch(IOException error){int code=error.HResult&65535;if(attempt>=3 || (code!=5 && code!=32 && code!=33))throw;}
                catch(UnauthorizedAccessException error){if(attempt>=3 || (error.HResult&65535)!=5)throw;}
                Thread.Sleep(250*(1<<attempt));
            }
        }
        internal static void Install(SetupPaths paths,bool noPath,StreamWriter log,Action<int,string> progress) {
            progress(2,"Verifying the complete release package…");Package.Verify();
            AppLedger existing;Dictionary<string,object> prior=Existing(paths,out existing);
            using(existing)using(RemovalLease oldLease=existing==null?null:new RemovalLease(existing)) {
                UserPath userPath=UserPath.Read();userPath.PlanAdd(Path.Combine(paths.Prefix,"bin"));
                if(noPath){userPath.Added=false;userPath.After=userPath.Before;}
                Directory.CreateDirectory(paths.Parent);
                foreach(string path in new string[]{paths.Temp,paths.Data,paths.Models}){Native.Ordinary(path);Directory.CreateDirectory(path);}
                using(Extraction extraction=new Extraction(paths.Temp)) {
                    string kit=extraction.Extract(progress);
                    Dictionary<string,object> manifest=Manifest(Path.Combine(kit,"payload-manifest.json"),true);
                    string build=JsonData.String(manifest,"build_id"),runtime=Path.Combine(kit,"runtime");Payload(runtime,manifest);
                    progress(68,"Checking the native application…");SelfCheck(runtime,paths,log);Payload(runtime,manifest);
                    // Keep these runtime roots shorter than the verified extraction root:
                    // the accepted runtime contains long, unchanged third-party notice names.
                    string stageRoot=Path.Combine(paths.Temp,"a-"+Guid.NewGuid().ToString("N").Substring(0,16));
                    string backup=Path.Combine(paths.Temp,"b-"+Guid.NewGuid().ToString("N").Substring(0,16));
                    using(AppLedger ledger=new AppLedger(stageRoot,true)) {
                        AppLedger installed=null,previous=null;
                        bool oldMoved=false,promoted=false,committed=false;
                        try {
                            string managed=Path.Combine(stageRoot,@"share\liquid-agent"),versionRoot=Path.Combine(managed,@"versions\"+build);
                            ledger.DirectoryAt(versionRoot);
                            ledger.Adopt(Path.Combine(versionRoot,"runtime"),extraction.MoveRuntime(runtime,Path.Combine(versionRoot,"runtime")));
                            string nonce=Guid.NewGuid().ToString("N");byte[] manifestBytes=File.ReadAllBytes(Path.Combine(kit,"payload-manifest.json"));
                            ledger.Bytes(Path.Combine(versionRoot,"payload-manifest.json"),manifestBytes);
                            ledger.Text(Path.Combine(versionRoot,".liquid-agent-version-owner.json"),JsonData.Text(new Dictionary<string,object>{
                                {"package_id","ai.lcrc.liquid-agent.native"},{"installation_nonce",nonce},{"build_id",build},{"platform","windows-x64"},
                                {"manifest_sha256",JsonData.HashText(Encoding.UTF8.GetString(manifestBytes))}})+"\n");
                            ledger.Bytes(Path.Combine(managed,"launch.ps1"),File.ReadAllBytes(Path.Combine(kit,"launch.ps1")));
                            ledger.Text(Path.Combine(managed,"data-directory.txt"),paths.Data+"\n");
                            ledger.Text(Path.Combine(managed,"current-version.txt"),build+"\n");
                            ledger.Bytes(Path.Combine(stageRoot,"liquid-agent.exe"),Package.LauncherBytes());
                            ledger.Text(Path.Combine(stageRoot,"liquid-agent.cmd"),Shim(nonce,true));
                            ledger.Text(Path.Combine(stageRoot,@"bin\liquid-agent.cmd"),Shim(nonce,false));
                            ledger.Text(Path.Combine(managed,".liquid-agent-owner.json"),JsonData.Text(CoreOwner(paths,nonce,
                                Package.HashFile(Path.Combine(managed,"launch.ps1")),Package.HashFile(Path.Combine(stageRoot,@"bin\liquid-agent.cmd"))))+"\n");
                            Dictionary<string,object> receipt=new Dictionary<string,object>{{"schema_version",2},{"storage_layout","nested"},{"product","ai.lcrc.liquid-agent.portable"},
                                {"prefix",paths.Prefix},{"data_directory",paths.Data},{"temp_directory",paths.Temp},{"build_id",build},
                                {"native_sha256",Package.NativeSha},{"launcher_sha256",Package.LauncherSha},
                                {"manifest_sha256",Package.HashFile(Path.Combine(versionRoot,"payload-manifest.json"))},{"nonce",nonce},{"archive_sha256",Package.ArchiveSha}};
                            foreach(KeyValuePair<string,object> item in PathRecord(userPath,prior,noPath))receipt.Add(item.Key,item.Value);
                            SaveReceipt(ledger,receipt);ledger.Verify();Payload(Path.Combine(versionRoot,"runtime"),manifest);extraction.Cleanup();
                            progress(73,prior==null?"Installing the verified application…":"Replacing the previous verified application; independent data is preserved…");
                            Native.Ordinary(paths.Prefix);Native.Ordinary(backup);
                            if(Native.Attributes(backup).HasValue)throw new IOException("An unknown backup directory was preserved.");
                            if(existing!=null && existing.Entries.Count>0) {
                                oldLease.Dispose();
                                previous=new AppLedger(backup,true);existing.TransferTo(previous);oldMoved=true;
                            }
                            installed=new AppLedger(paths.Prefix,false,true);installed.Verify();
                            ledger.TransferTo(installed);promoted=true;
                            installed.Verify();Payload(Path.Combine(paths.Prefix,@"share\liquid-agent\versions\"+build+"\\runtime"),manifest);
                            if(!noPath)userPath.Apply();committed=true;
                            if(oldMoved) {
                                try {
                                    using(RemovalLease previousLease=new RemovalLease(previous))previous.Delete(previousLease);
                                }catch(Exception cleanupError){log.WriteLine("Installation is ready. Previous owned application cleanup was deferred: "+backup+" | "+cleanupError.Message);}
                            }
                            try{ledger.Delete();}catch(Exception cleanupError){log.WriteLine("Installation is ready. Empty owned staging cleanup was deferred: "+stageRoot+" | "+cleanupError.Message);}
                            progress(77,"Application installed. Current-user PATH is configured automatically.");
                        }catch(Exception primaryError) {
                            log.WriteLine("Primary installation failure: "+primaryError.ToString());
                            if(!committed) {
                                if(userPath.Applied) {
                                    try{UserPath.Remove(userPath.Record(),Path.Combine(paths.Prefix,"bin"));}
                                    catch(Exception pathError){log.WriteLine("PATH rollback was not confirmed; both owned application scenes were preserved: "+pathError.Message);throw;}
                                }
                                try {
                                    if(promoted){installed.TransferTo(ledger);promoted=false;}
                                    if(oldMoved){previous.TransferTo(existing);oldMoved=false;previous.Delete();}
                                    if(existing!=null)existing.Verify();
                                    ledger.Delete();
                                }catch(Exception rollbackError){
                                    log.WriteLine("Application rollback preserved a changed or occupied scene: "+rollbackError.Message);
                                    throw new IOException("Installation stopped. Application files were preserved"+(oldMoved?" at "+backup:"")+"; see the log. "+primaryError.Message+" Recovery was not confirmed: "+rollbackError.Message,primaryError);
                                }
                            }
                            throw;
                        }finally{if(installed!=null)installed.Dispose();if(previous!=null)previous.Dispose();}
                    }
                }
            }
        }
        internal static void Uninstall(SetupPaths paths,bool complete,string logPath,StreamWriter log,Action<int,string> progress,out PrivateRemoval cleanup) {
            cleanup=null;
            progress(5,"Verifying the installer and existing application ownership…");Package.Verify();
            AppLedger ledger;Dictionary<string,object> receipt=Existing(paths,out ledger,complete);
            if(receipt==null && (!complete || ledger==null || !StorageOwner.Exists(paths))){if(ledger!=null)ledger.Dispose();throw new IOException("An owned installation or retained storage was not found; all files were preserved.");}
            using(ledger)using(RemovalLease removal=new RemovalLease(ledger)) {
                if(complete){progress(68,"Checking that all Data and Temp files can be deleted safely; large model files may take time…");cleanup=new PrivateRemoval(paths,logPath);}
                progress(complete?73:35,complete?"Removing the application and selected private storage…":"Removing the owned command entry and application; data and models are kept…");
                if(receipt!=null){UserPath.Remove(receipt,Path.Combine(paths.Prefix,"bin"));ledger.Delete(removal);}
            }
            log.WriteLine(complete?"Application removed. Complete private storage removal will follow after this log closes.":"Application removed. Data, Temp and models were preserved at "+paths.Prefix);
            progress(complete?94:95,complete?"Finishing complete uninstall…":"Application removed. Data, Temp and models were preserved.");
        }
    }
    internal sealed class ModelOption {
        public string Tag {get;private set;}public string Label {get;private set;}
        internal ModelOption(string tag,string label){Tag=tag;Label=label;}
        public override string ToString(){return Label;}
    }
    internal static class LocalModels {
        internal static readonly ModelOption[] Catalog={
            new ModelOption("qwen3.5:4b","Qwen 3.5 4B — about 3.5 GiB download / 7 GiB working memory"),
            new ModelOption("qwen3.5:9b","Qwen 3.5 9B — about 7 GiB download / 12 GiB working memory"),
            new ModelOption("qwen3.8:27b","Qwen 3.8 27B — about 18 GiB download / 24 GiB working memory"),
            new ModelOption("muse-glimmer:30b-q4_K_M","Muse Glimmer 30B — about 17 GiB download / 22 GiB working memory")};
        internal static void ValidateTags(string[] tags) {
            if(tags==null || tags.Distinct().Count()!=tags.Length || tags.Any(t=>!Catalog.Any(c=>c.Tag==t)))
                throw new IOException("Choose local models from the reviewed catalog.");
        }
        static string Id(string tag){using(SHA256 hash=SHA256.Create())return "local-"+Package.Hex(hash.ComputeHash(Encoding.UTF8.GetBytes(tag))).Substring(0,12);}
        static object[] Array(Dictionary<string,object> row,string key){return JsonData.List(row,key).Cast<object>().ToArray();}
        static HashSet<string> Profiles(Dictionary<string,object> listed) {
            HashSet<string> ids=new HashSet<string>(StringComparer.Ordinal);
            foreach(object item in Array(listed,"profiles")) {
                Dictionary<string,object> row=item as Dictionary<string,object>;
                if(row==null || !ids.Add(JsonData.String(row,"id")))throw new IOException("The local model manager returned invalid or duplicate profiles.");
            }
            return ids;
        }
        static bool MatchingModels(object[] rows,string[] expected,bool plan) {
            if(rows.Length!=expected.Length)return false;HashSet<string> found=new HashSet<string>(StringComparer.Ordinal);
            foreach(object item in rows) {
                Dictionary<string,object> row=item as Dictionary<string,object>;if(row==null)return false;
                string tag=JsonData.String(row,"model");
                if(!expected.Contains(tag) || !found.Add(tag) || JsonData.String(row,"id")!=Id(tag) || (plan && !JsonData.Bool(row,"eligible")))return false;
            }
            return found.Count==expected.Length;
        }
        internal static void Provision(SetupPaths paths,string[] selected,StreamWriter log,Action<int,string> progress) {
            ValidateTags(selected);if(selected.Length==0)return;
            string managed=Path.Combine(paths.Prefix,@"share\liquid-agent");
            string build=File.ReadAllText(Path.Combine(managed,"current-version.txt")).Trim();
            if(!Regex.IsMatch(build,@"^[A-Za-z0-9][A-Za-z0-9._+-]*$"))throw new IOException("The installed runtime selection is invalid.");
            string runtime=Path.Combine(managed,@"versions\"+build+@"\runtime"),store=Path.Combine(paths.Models,"ollama");Native.Ordinary(store);
            progress(80,"Checking the existing local model configuration…");
            Dictionary<string,object> listed=JsonData.Serializer.Deserialize<Dictionary<string,object>>(PortableInstaller.NativeCommand(runtime,paths,new string[]{"local-models","list"},log));
            HashSet<string> ids=Profiles(listed);string[] missing=selected.Where(t=>!ids.Contains(Id(t))).ToArray();
            foreach(string tag in selected.Where(t=>ids.Contains(Id(t))))log.WriteLine("Preserved existing local model profile: "+Id(tag));
            if(missing.Length==0){progress(94,"Selected local model profiles already exist and were preserved.");return;}
            object existingManaged;
            if(listed.TryGetValue("managed",out existingManaged)) {
                Dictionary<string,object> config=existingManaged as Dictionary<string,object>;
                if(config==null)throw new IOException("The existing local runtime configuration is invalid and was preserved.");
                if(config.Count!=0) {
                    if(config.Count!=4 || !JsonData.Same(JsonData.String(config,"binary"),Path.Combine(store,@"runtime\v0.34.2\ollama.exe")) ||
                        !JsonData.Same(JsonData.String(config,"models_dir"),store) || JsonData.Number(config,"port")!=11435 ||
                        JsonData.String(config,"runtime_version")!="v0.34.2")
                        throw new IOException("An existing local runtime uses different settings and was preserved. Add models from the application's Models page.");
                }
            }
            List<string> args=new List<string>{"local-models","setup","--models-dir",store};
            foreach(string tag in missing){args.Add("--model");args.Add(tag);}
            progress(82,"Checking memory and disk space for the selected local models…");
            List<string> planning=new List<string>(args);planning.Add("--dry-run");
            Dictionary<string,object> plan=JsonData.Serializer.Deserialize<Dictionary<string,object>>(PortableInstaller.NativeCommand(runtime,paths,planning.ToArray(),log));
            if(!MatchingModels(Array(plan,"models"),missing,true))
                throw new IOException("The selected local models were not confirmed as a fit for current memory and disk space. Choose fewer or smaller models; nothing was downloaded.");
            string report=Path.Combine(store,"liquid-local-install-report.json");Native.Ordinary(report);
            string priorSha=null;DateTime priorWrite=DateTime.MinValue;
            if(Native.Attributes(report).HasValue){Native.Identity(report);priorSha=Package.HashFile(report);priorWrite=File.GetLastWriteTimeUtc(report);}
            args.Add("--install-runtime");args.Add("--yes");
            progress(86,"Downloading and configuring the selected local models. This can take a while; the installation log shows download details…");
            PortableInstaller.NativeCommand(runtime,paths,args.ToArray(),log);Native.Ordinary(report);Native.Identity(report);
            if(priorSha!=null && Package.HashFile(report)==priorSha && File.GetLastWriteTimeUtc(report)==priorWrite)
                throw new IOException("The local model completion report was not refreshed; existing data was preserved.");
            Dictionary<string,object> result=JsonData.Read(report);
            if(!MatchingModels(Array(result,"installed"),missing,false) || Array(result,"failed").Length!=0 || JsonData.Number(result,"skipped")!=0)
                throw new IOException("The selected local models were not all installed. The application and existing data were preserved; see the log.");
            HashSet<string> registered=Profiles(JsonData.Serializer.Deserialize<Dictionary<string,object>>(
                PortableInstaller.NativeCommand(runtime,paths,new string[]{"local-models","list"},log)));
            if(selected.Any(t=>!registered.Contains(Id(t))))throw new IOException("Not all selected local models were registered; existing data was preserved.");
            progress(94,"Local models installed and registered. The current cloud model selection was preserved.");
        }
    }

    internal sealed class SetupResult {
        internal bool Passed,ApplicationReady,CompleteUninstall;internal string Error,Log;internal SetupPaths Paths;
    }
    internal static class SetupSession {
        internal static SetupResult Run(string parent,bool uninstall,bool noPath,bool complete,string[] models,Action<int,string> progress) {
            SetupResult result=new SetupResult {CompleteUninstall=complete};PrivateRemoval cleanup=null;
            try {
                LocalModels.ValidateTags(models);
                if(uninstall && models.Length!=0)throw new IOException("Local model choices apply only to installation.");
                if(complete && !uninstall)throw new IOException("Complete removal applies only to uninstall.");
                result.Paths=SetupPaths.FromParent(parent);
                PortableInstaller.Preflight(result.Paths,uninstall,complete);
                if(!uninstall)foreach(string path in new string[]{result.Paths.Data,result.Paths.Models}){Native.Ordinary(path);Directory.CreateDirectory(path);}
                Native.Ordinary(result.Paths.Temp);if(!complete)Directory.CreateDirectory(result.Paths.Temp);
                if(!uninstall)StorageOwner.Ensure(result.Paths);
                bool diskLog=Directory.Exists(result.Paths.Temp);
                if(diskLog)result.Log=Path.Combine(result.Paths.Temp,"setup-log-"+Guid.NewGuid().ToString("N")+".txt");
                using(StreamWriter log=new StreamWriter(diskLog?(Stream)new FileStream(result.Log,FileMode.CreateNew,FileAccess.Write,FileShare.Read):new MemoryStream(),new UTF8Encoding(false))) {
                    log.AutoFlush=true;log.WriteLine("LIQUID-Agent setup "+Package.Version+" | "+DateTime.UtcNow.ToString("o"));
                    log.WriteLine("Operation: "+(uninstall?"uninstall":"install"));log.WriteLine("Prefix: "+result.Paths.Prefix);
                    log.WriteLine("Data: "+result.Paths.Data);log.WriteLine("Temp: "+result.Paths.Temp);
                    try {
                        if(uninstall)PortableInstaller.Uninstall(result.Paths,complete,result.Log,log,progress,out cleanup);
                        else {
                            PortableInstaller.Install(result.Paths,noPath,log,progress);result.ApplicationReady=true;
                            LocalModels.Provision(result.Paths,models,log,progress);
                        }
                        log.WriteLine(complete?"Application removal passed. Closing the log before complete private storage removal.":"Setup result: passed");
                    }catch(Exception error){log.WriteLine(error.ToString());log.WriteLine("Setup result: failed");throw;}
                }
                if(cleanup!=null){cleanup.Complete();result.Log=null;}
                result.Passed=true;progress(100,uninstall?(complete?"Complete uninstall finished. Application, Data, Temp, models and saved settings were deleted.":"Uninstall complete. Data, Temp and local models were preserved."):
                    "Installation complete. Open a new Command Prompt or PowerShell and run liquid-agent.");
            }catch(Exception error){result.Error=error.Message;}finally{if(cleanup!=null)cleanup.Dispose();}
            return result;
        }
    }

    internal sealed class SetupForm : Form {
        readonly TextBox parent=new TextBox();
        readonly Button browse=new Button(),start=new Button(),close=new Button(),viewLog=new Button();
        readonly ComboBox operation=new ComboBox();readonly CheckedListBox models=new CheckedListBox();
        readonly CheckBox complete=new CheckBox();
        readonly Label preview=new Label(),status=new Label();readonly ProgressBar progress=new ProgressBar();
        readonly BackgroundWorker worker=new BackgroundWorker();bool running;SetupResult result;
        static Bitmap BrandImage(byte[] bytes) {
            using(MemoryStream source=new MemoryStream(bytes))using(Image image=Image.FromStream(source))return new Bitmap(image);
        }
        internal SetupForm(string initialParent) {
            Text="LIQUID-Agent Setup";Name="LiquidAgentSetup";
            StartPosition=FormStartPosition.CenterScreen;ClientSize=new Size(780,730);MinimumSize=new Size(660,650);MaximizeBox=false;
            Icon=System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            Font=new Font("Segoe UI",9);BackColor=Color.White;AutoScaleMode=AutoScaleMode.Dpi;
            Panel footer=new Panel{Dock=DockStyle.Bottom,Height=157,Padding=new Padding(26,8,26,16)};Controls.Add(footer);
            Panel content=new Panel{Dock=DockStyle.Fill,AutoScroll=true,Padding=new Padding(26,0,26,0)};Controls.Add(content);content.BringToFront();
            PictureBox logo=new PictureBox{Name="BrandLogo",AccessibleName="LIQUID-Agent logo",BackColor=Color.White,SizeMode=PictureBoxSizeMode.Zoom};
            logo.Image=BrandImage(Package.BrandBytes("Lcrc.LiquidSetup.BrandLogo.png",Package.LogoSha));logo.SetBounds(28,17,64,64);content.Controls.Add(logo);
            PictureBox wordmark=new PictureBox{Name="BrandWordmark",AccessibleName="LIQUID-Agent",BackColor=Color.White,SizeMode=PictureBoxSizeMode.Zoom};
            using(Bitmap original=BrandImage(Package.BrandBytes("Lcrc.LiquidSetup.Wordmark.png",Package.WordmarkSha))) {
                if(original.Width<2111 || original.Height<557)throw new IOException("The original application wordmark dimensions are invalid.");
                wordmark.Image=original.Clone(new Rectangle(61,197,2050,360),System.Drawing.Imaging.PixelFormat.Format32bppArgb);
            }
            wordmark.SetBounds(113,14,430,76);content.Controls.Add(wordmark);
            FormClosed+=(s,e)=>{logo.Image.Dispose();wordmark.Image.Dispose();};
            Label intro=new Label{Text="Complete Web workspace and CLI · "+Package.Version+" (Windows x64)\nChoose a parent folder. LIQUID-Agent contains the application, Temp and Data."};
            intro.SetBounds(28,98,710,43);content.Controls.Add(intro);
            Label location=new Label{Text="Installation location (parent folder)"};location.SetBounds(28,149,690,23);content.Controls.Add(location);
            parent.SetBounds(28,177,580,28);parent.Anchor=AnchorStyles.Top|AnchorStyles.Left|AnchorStyles.Right;
            parent.Name="InstallationParent";parent.AccessibleName="Installation parent folder";
            parent.Text=initialParent??(Directory.Exists(@"D:\")?@"D:\":Environment.GetFolderPath(Environment.SpecialFolder.UserProfile));content.Controls.Add(parent);
            browse.Text="Browse…";browse.SetBounds(623,174,106,32);browse.Anchor=AnchorStyles.Top|AnchorStyles.Right;content.Controls.Add(browse);
            preview.SetBounds(28,216,700,71);preview.ForeColor=Color.FromArgb(65,75,90);preview.Anchor=AnchorStyles.Top|AnchorStyles.Left|AnchorStyles.Right;content.Controls.Add(preview);
            Label action=new Label{Text="Operation"};action.SetBounds(28,295,75,26);content.Controls.Add(action);
            operation.Name="Operation";operation.AccessibleName="Installation operation";operation.DropDownStyle=ComboBoxStyle.DropDownList;
            operation.Items.AddRange(new object[]{"Install","Uninstall"});operation.SelectedIndex=0;operation.SetBounds(107,290,340,30);content.Controls.Add(operation);
            complete.Text="Completely uninstall (delete Data, Temp, models and saved settings)";complete.Name="CompleteUninstall";complete.AccessibleName=complete.Text;
            complete.Checked=false;complete.Visible=false;complete.Enabled=false;complete.SetBounds(28,325,701,30);content.Controls.Add(complete);
            Label modelTitle=new Label{Text="Optional local AI models",Font=new Font("Segoe UI",10,FontStyle.Bold)};modelTitle.SetBounds(28,332,690,26);content.Controls.Add(modelTitle);
            Label modelNote=new Label{Text="Select only what you need. Download sizes and memory requirements are estimates.\nDownloads use the internet; available disk space and memory are checked first."};
            modelNote.SetBounds(28,362,700,43);content.Controls.Add(modelNote);
            Label removalNotice=new Label{Name="CompleteUninstallNotice",Visible=false,Text="Completely uninstall permanently deletes all data and models. This cannot be undone.\nLeave it unchecked to keep Data, Temp, models and saved settings."};
            removalNotice.SetBounds(28,368,700,70);content.Controls.Add(removalNotice);
            models.Name="LocalModels";models.AccessibleName="Optional local models";models.CheckOnClick=true;models.BorderStyle=BorderStyle.FixedSingle;
            models.SetBounds(28,413,701,102);models.Anchor=AnchorStyles.Top|AnchorStyles.Left|AnchorStyles.Right;
            foreach(ModelOption model in LocalModels.Catalog)models.Items.Add(model.Label,false);content.Controls.Add(models);
            Label note=new Label{Text="PATH is configured automatically. Start from a new terminal with liquid-agent or liquid-agent cli.\nData and models are kept unless Completely uninstall is explicitly selected."};
            note.SetBounds(28,528,700,44);content.Controls.Add(note);
            status.Text="Ready. Click Install to begin.";status.Name="SetupStatus";status.SetBounds(28,8,700,54);
            status.Anchor=AnchorStyles.Top|AnchorStyles.Left|AnchorStyles.Right;footer.Controls.Add(status);
            progress.Name="SetupProgress";progress.SetBounds(28,70,701,18);progress.Anchor=AnchorStyles.Top|AnchorStyles.Left|AnchorStyles.Right;footer.Controls.Add(progress);
            viewLog.Text="View log";viewLog.SetBounds(28,104,100,36);viewLog.Visible=false;footer.Controls.Add(viewLog);
            start.Text="Install";start.Name="StartOperation";start.SetBounds(497,104,124,36);start.Anchor=AnchorStyles.Top|AnchorStyles.Right;footer.Controls.Add(start);
            close.Text="Close";close.SetBounds(634,104,95,36);close.Anchor=AnchorStyles.Top|AnchorStyles.Right;footer.Controls.Add(close);
            AcceptButton=start;CancelButton=close;
            parent.TextChanged+=(s,e)=>UpdatePreview();UpdatePreview();
            browse.Click+=(s,e)=>{using(FolderBrowserDialog dialog=new FolderBrowserDialog()){
                dialog.Description="Select the parent folder. LIQUID-Agent with Temp and Data subfolders is created inside it.";dialog.ShowNewFolderButton=true;
                if(Directory.Exists(parent.Text))dialog.SelectedPath=parent.Text;if(dialog.ShowDialog(this)==DialogResult.OK)parent.Text=dialog.SelectedPath;
            }};
            operation.SelectedIndexChanged+=(s,e)=>{bool uninstall=operation.SelectedIndex==1;start.Text=uninstall?"Uninstall":"Install";models.Enabled=models.Visible=modelTitle.Visible=modelNote.Visible=!uninstall;removalNotice.Visible=uninstall;complete.Visible=complete.Enabled=uninstall;if(!uninstall)complete.Checked=false;if(!running)status.Text="Ready. Click "+start.Text+" to begin.";};
            close.Click+=(s,e)=>Close();FormClosing+=(s,e)=>{if(running)e.Cancel=true;};
            viewLog.Click+=(s,e)=>{try{Process.Start("notepad.exe",PortableInstaller.Quote(result.Log));}catch(Exception error){status.Text="Unable to open the log: "+error.Message;}};
            worker.WorkerReportsProgress=true;
            worker.DoWork+=(s,e)=>{object[] options=(object[])e.Argument;e.Result=SetupSession.Run((string)options[0],(bool)options[1],(bool)options[2],(bool)options[3],(string[])options[4],(p,t)=>worker.ReportProgress(p,t));};
            worker.ProgressChanged+=(s,e)=>{
                status.Text=(string)e.UserState;
                if(e.ProgressPercentage>=68 && e.ProgressPercentage<95){progress.Style=ProgressBarStyle.Marquee;progress.MarqueeAnimationSpeed=30;}
                else{progress.Style=ProgressBarStyle.Continuous;progress.Value=Math.Min(100,e.ProgressPercentage);}
            };
            worker.RunWorkerCompleted+=(s,e)=>{
                running=false;close.Enabled=true;progress.Style=ProgressBarStyle.Continuous;
                result=e.Error==null?(SetupResult)e.Result:new SetupResult{Error=e.Error.Message};
                progress.Value=result.Passed?100:0;
                status.Text=result.Passed?(operation.SelectedIndex==1?
                    (result.CompleteUninstall?"Complete uninstall finished. Application, Data, Temp, models and saved settings were deleted. You may close this window.":"Uninstall complete. Data, Temp and local models were preserved. You may close this window."):
                    "Installation complete. Open a new Command Prompt or PowerShell and run liquid-agent, or liquid-agent cli. You may close this window."):
                    (result.ApplicationReady?"Application installed. Optional local model setup did not finish: "+result.Error:"Operation not completed: "+result.Error);
                viewLog.Visible=result.Log!=null && File.Exists(result.Log);viewLog.Enabled=viewLog.Visible;
                parent.Enabled=browse.Enabled=operation.Enabled=!result.Passed;models.Enabled=!result.Passed && operation.SelectedIndex==0;
                complete.Enabled=!result.Passed && operation.SelectedIndex==1;
                start.Visible=!result.Passed;start.Enabled=!result.Passed;AcceptButton=result.Passed?null:start;
            };
            start.Click+=(s,e)=>{
                try{SetupPaths.FromParent(parent.Text);}catch(Exception error){status.Text=error.Message;return;}
                bool uninstall=operation.SelectedIndex==1,purge=uninstall && complete.Checked;
                string[] selected=uninstall?new string[0]:models.CheckedIndices.Cast<int>().Select(i=>LocalModels.Catalog[i].Tag).ToArray();
                bool isolated=Environment.GetEnvironmentVariable("LCRC_SETUP_TEST_NOPATH")=="1";
                running=true;parent.Enabled=browse.Enabled=operation.Enabled=models.Enabled=complete.Enabled=start.Enabled=close.Enabled=viewLog.Enabled=false;
                progress.Value=0;status.Text="Starting. Please keep this window open…";
                try{worker.RunWorkerAsync(new object[]{parent.Text,uninstall,isolated,purge,selected});}
                catch(Exception error){running=false;parent.Enabled=browse.Enabled=operation.Enabled=start.Enabled=close.Enabled=true;models.Enabled=operation.SelectedIndex==0;complete.Enabled=operation.SelectedIndex==1;status.Text="Unable to start: "+error.Message;}
            };
        }
        void UpdatePreview(){try{SetupPaths p=SetupPaths.FromParent(parent.Text);preview.Text="Application: "+p.Prefix+"\nTemporary: "+p.Temp+"\nData: "+p.Data+"\nModels: "+p.Models;}catch{preview.Text="Enter or browse to an installation parent folder on a local drive.";}}
    }

    internal static class Program {
        [STAThread] static int Main(string[] args) {
            try {
                AppContext.SetSwitch("Switch.System.IO.UseLegacyPathHandling",false);AppContext.SetSwitch("Switch.System.IO.BlockLongPaths",false);
                if(args.Length==0 || (args.Length==2 && args[0]=="--gui")) {
                    Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
                    Application.Run(new SetupForm(args.Length==2?args[1]:null));return 0;
                }
                Console.SetOut(new StreamWriter(Console.OpenStandardOutput(),new UTF8Encoding(false)){AutoFlush=true});
                Console.SetError(new StreamWriter(Console.OpenStandardError(),new UTF8Encoding(false)){AutoFlush=true});
                if(args.Length==1 && args[0]=="--verify"){Package.Verify();Console.WriteLine("Verified immutable payload and portable launcher.");return 0;}
                if(args.Length==1 && args[0]=="--list-models"){foreach(ModelOption model in LocalModels.Catalog)Console.WriteLine(model.Tag+" | "+model.Label);return 0;}
                if(args.Length>=1 && args[0]=="--validate-models"){LocalModels.ValidateTags(args.Skip(1).ToArray());return 0;}
                if(args.Length==2 && args[0]=="--validate-parent"){SetupPaths paths=SetupPaths.FromParent(args[1]);Console.WriteLine(paths.Prefix+"\n"+paths.Temp+"\n"+paths.Data);return 0;}
                if(args.Length>=2 && (args[0]=="--install" || args[0]=="--uninstall")) {
                    bool noPath=false,complete=false;List<string> models=new List<string>();
                    for(int index=2;index<args.Length;index++) {
                        if(args[index]=="--no-path")noPath=true;
                        else if(args[index]=="--purge-data")complete=true;
                        else if(args[index]=="--model" && index+1<args.Length)models.Add(args[++index]);
                        else throw new IOException("Unknown or incomplete installer option: "+args[index]);
                    }
                    SetupResult result=SetupSession.Run(args[1],args[0]=="--uninstall",noPath,complete,models.ToArray(),(p,t)=>Console.WriteLine(p+"% "+t));
                    if(result.Log!=null && File.Exists(result.Log))Console.WriteLine("Log: "+result.Log);
                    if(!result.Passed)Console.Error.WriteLine((result.ApplicationReady?"Application installed. Optional local model setup did not finish: ":"Operation not completed: ")+result.Error);
                    return result.Passed?0:1;
                }
                Console.Error.WriteLine("Use the graphical installer, or --install/--uninstall <absolute parent> [--no-path] [--model TAG] [--purge-data (uninstall only)].");return 2;
            }catch(Exception error) {
                if(args.Length==0)MessageBox.Show(error.Message,"LIQUID-Agent Setup",MessageBoxButtons.OK,MessageBoxIcon.Error);
                else Console.Error.WriteLine("Operation not completed: "+error.Message);
                return 1;
            }
        }
    }
}
