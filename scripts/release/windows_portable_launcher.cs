// Portable console entry point. The scientific application remains the accepted native executable.
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using Microsoft.Win32.SafeHandles;

namespace Lcrc.Release {
    internal static class PortableLauncher {
        internal const string ConfigurationResource = "Lcrc.Portable.Configuration";
        private const string NativeProduct = "ai.lcrc.liquid-agent.native";
        private const string PortableProduct = "ai.lcrc.liquid-agent.portable";
        private const string PortProduct = "ai.lcrc.liquid-agent.web-port";
        private static readonly JavaScriptSerializer Json = new JavaScriptSerializer();

        [StructLayout(LayoutKind.Sequential)]
        private struct FileInformation {
            internal uint Attributes, CreationLow, CreationHigh, AccessLow, AccessHigh,
                WriteLow, WriteHigh, VolumeSerial, SizeHigh, SizeLow, Links, IndexHigh, IndexLow;
        }
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        private static extern uint GetFileAttributesW(string path);
        [DllImport("kernel32.dll", SetLastError=true)]
        private static extern bool GetFileInformationByHandle(SafeFileHandle handle, out FileInformation info);

        private sealed class Record {
            internal Dictionary<string,object> Value;
            internal string Identity, Sha;
        }

        private static string Full(string path) {
            return Path.GetFullPath(path).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        }
        private static bool Same(string a, string b) {
            return Path.IsPathRooted(a) && String.Equals(a,Full(a),StringComparison.OrdinalIgnoreCase) &&
                String.Equals(Full(a), Full(b), StringComparison.OrdinalIgnoreCase);
        }
        private static uint? Attributes(string path) {
            uint value=GetFileAttributesW("\\\\?\\"+Path.GetFullPath(path));
            if(value!=UInt32.MaxValue)return value;
            int error=Marshal.GetLastWin32Error();
            if(error==2 || error==3)return null;
            throw new Win32Exception(error, "Cannot inspect an application path.");
        }
        private static void Ordinary(string path) {
            string original=Path.GetFullPath(path), walk=original;
            while(!String.IsNullOrEmpty(walk)) {
                uint? attrs=Attributes(walk);
                if(attrs.HasValue && (attrs.Value & 1024)!=0)
                    throw new IOException("A linked application or data path was preserved: "+walk);
                if(walk!=original && attrs.HasValue && (attrs.Value & 16)==0)
                    throw new IOException("An application parent is a file: "+walk);
                string parent=Path.GetDirectoryName(walk);if(parent==walk)break;walk=parent;
            }
        }
        private static void DirectoryRequired(string path) {
            Ordinary(path);uint? attrs=Attributes(path);
            if(!attrs.HasValue || (attrs.Value & 16)==0)
                throw new IOException("An application directory is unavailable: "+path);
        }
        private static string Identity(FileStream stream, bool writable) {
            FileInformation info;
            if(!GetFileInformationByHandle(stream.SafeFileHandle,out info))throw new Win32Exception(Marshal.GetLastWin32Error());
            if((info.Attributes & (1024|16))!=0 || (writable && (info.Attributes & 1)!=0) ||
                info.Links!=1 || info.VolumeSerial==0 || (info.IndexHigh==0 && info.IndexLow==0))
                throw new IOException("An unknown, linked or read-only launch record was preserved.");
            return info.VolumeSerial.ToString("x8")+":"+info.IndexHigh.ToString("x8")+info.IndexLow.ToString("x8")+":"+info.Attributes.ToString("x8")+":"+info.CreationHigh.ToString("x8")+info.CreationLow.ToString("x8");
        }
        private static string Hash(Stream stream) {
            long position=stream.Position;stream.Position=0;
            try {using(SHA256 sha=SHA256.Create())return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-","").ToLowerInvariant();}
            finally {stream.Position=position;}
        }
        private static string HashFile(string path) {
            Ordinary(path);
            using(FileStream file=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read)) {
                string id=Identity(file,false), sha=Hash(file);
                if(Identity(file,false)!=id)throw new IOException("An application file changed while being inspected.");
                Ordinary(path);return sha;
            }
        }
        private static Record ReadRecord(string path, bool writable) {
            Ordinary(path);
            using(FileStream file=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read)) {
                string identity=Identity(file,writable), sha=Hash(file);
                if(file.Length>1024*1024)throw new IOException("An invalid application record was preserved.");
                file.Position=0;
                string text;
                using(StreamReader reader=new StreamReader(file,new UTF8Encoding(false,true),true,4096,true))text=reader.ReadToEnd();
                Dictionary<string,object> value=Json.Deserialize<Dictionary<string,object>>(text);
                if(value==null || Identity(file,writable)!=identity || Hash(file)!=sha)
                    throw new IOException("An application record changed or is invalid.");
                Ordinary(path);return new Record{Value=value,Identity=identity,Sha=sha};
            }
        }
        private static string ReadText(string path) {
            Ordinary(path);
            using(FileStream file=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read)) {
                string identity=Identity(file,false);
                if(file.Length>4096)throw new IOException("An invalid application pointer was preserved.");
                string text;
                using(StreamReader reader=new StreamReader(file,new UTF8Encoding(false,true),true,4096,true))text=reader.ReadToEnd().Trim();
                if(Identity(file,false)!=identity)throw new IOException("An application pointer changed.");
                Ordinary(path);return text;
            }
        }
        private static string Text(Dictionary<string,object> value, string name) {
            object result;
            if(!value.TryGetValue(name,out result) || !(result is string))throw new IOException("An application record is missing "+name+".");
            return (string)result;
        }
        private static bool Integer(Dictionary<string,object> value,string name,int expected) {
            object result;return value.TryGetValue(name,out result) && result is int && (int)result==expected;
        }
        private static bool Sha(string value) {return Regex.IsMatch(value,"^[a-f0-9]{64}$");}
        private static void ExactKeys(Dictionary<string,object> value,params string[] expected) {
            if(value.Count!=expected.Length)throw new IOException("An unknown application record was preserved.");
            foreach(string key in expected)if(!value.ContainsKey(key))throw new IOException("An incomplete application record was preserved.");
        }
        private static Dictionary<string,object> Configuration() {
            using(Stream resource=Assembly.GetExecutingAssembly().GetManifestResourceStream(ConfigurationResource)) {
                if(resource==null || resource.Length>8192)throw new IOException("The launcher's release binding is missing.");
                Dictionary<string,object> config;
                using(StreamReader reader=new StreamReader(resource,new UTF8Encoding(false,true)))config=Json.Deserialize<Dictionary<string,object>>(reader.ReadToEnd());
                if(config==null)throw new IOException("The launcher's release binding is invalid.");
                ExactKeys(config,"schema_version","version","build_id","platform","native_sha256","manifest_sha256");
                if(!Integer(config,"schema_version",1) || Text(config,"platform")!="windows-x64" ||
                    !Regex.IsMatch(Text(config,"build_id"),"^[A-Za-z0-9][A-Za-z0-9._+-]*$") ||
                    String.IsNullOrEmpty(Text(config,"version")) || !Sha(Text(config,"native_sha256")) || !Sha(Text(config,"manifest_sha256")))
                    throw new IOException("The launcher's release binding is invalid.");
                return config;
            }
        }

        // Quote for the Windows native argument parser, without involving cmd.exe or PowerShell.
        private static string Quote(string arg) {
            StringBuilder result=new StringBuilder("\"");int slashes=0;
            foreach(char ch in arg) {
                if(ch=='\\'){slashes++;continue;}
                if(ch=='\"'){result.Append('\\',slashes*2+1);result.Append(ch);slashes=0;continue;}
                result.Append('\\',slashes);slashes=0;result.Append(ch);
            }
            result.Append('\\',slashes*2);result.Append('"');return result.ToString();
        }
        private static string Arguments(IEnumerable<string> args) {
            List<string> quoted=new List<string>();foreach(string arg in args)quoted.Add(Quote(arg));return String.Join(" ",quoted.ToArray());
        }
        private static bool IsWeb(string[] args) {
            if(args.Length==0 || args[0]=="web")return true;
            if(args[0]=="--help" || args[0]=="-h" || args[0]=="--version" || args[0]=="--self-check")return false;
            return args[0].StartsWith("--",StringComparison.Ordinal);
        }
        private static bool HasPort(string[] args) {
            foreach(string arg in args)if(arg=="--port" || arg.StartsWith("--port=",StringComparison.Ordinal))return true;return false;
        }
        private static bool Help(string[] args) {
            foreach(string arg in args)if(arg=="--help" || arg=="-h")return true;return false;
        }
        private static int? Available(int wanted) {
            using(Socket socket=new Socket(AddressFamily.InterNetwork,SocketType.Stream,ProtocolType.Tcp)) {
                socket.ExclusiveAddressUse=true;
                try {socket.Bind(new IPEndPoint(IPAddress.Loopback,wanted));return ((IPEndPoint)socket.LocalEndPoint).Port;}
                catch(SocketException error) {
                    if(wanted!=0 && (error.SocketErrorCode==SocketError.AddressAlreadyInUse || error.SocketErrorCode==SocketError.AccessDenied))return null;
                    throw;
                }
            }
        }
        private static int NewPort() {
            for(int attempt=0;attempt<32;attempt++){int port=Available(0).Value;if(port!=8765)return port;}
            throw new IOException("Cannot select a free local Web port.");
        }
        private static int ReadPort(string path,string data) {
            Record record=ReadRecord(path,true);Dictionary<string,object> value=record.Value;
            ExactKeys(value,"schema_version","product","data_directory","port");object port;
            if(!Integer(value,"schema_version",1) || Text(value,"product")!=PortProduct || !Same(Text(value,"data_directory"),data) ||
                !value.TryGetValue("port",out port) || !(port is int) || (int)port<1 || (int)port>65535 || (int)port==8765)
                throw new IOException("An unknown or invalid Web port record was preserved.");
            Record again=ReadRecord(path,true);
            if(again.Identity!=record.Identity || again.Sha!=record.Sha)throw new IOException("A changed Web port record was preserved.");
            return (int)port;
        }
        private static int WebPort(string data) {
            DirectoryRequired(data);string tasks=Path.Combine(data,"tasks");Ordinary(tasks);
            if(!Attributes(tasks).HasValue)Directory.CreateDirectory(tasks);DirectoryRequired(tasks);
            string state=Path.Combine(tasks,".liquid-agent-web-port.json");Ordinary(state);
            int primary;
            if(Attributes(state).HasValue)primary=ReadPort(state,data);
            else {
                string lockPath=Path.Combine(tasks,".liquid-agent-web-port.lock");FileStream lease=null;
                for(int attempt=0;attempt<30;attempt++) {
                    Ordinary(lockPath);
                    try {lease=new FileStream(lockPath,FileMode.CreateNew,FileAccess.ReadWrite,FileShare.None,4096,FileOptions.DeleteOnClose);break;}
                    catch(IOException){if(attempt==29)throw new IOException("An existing Web port lock was preserved.");Thread.Sleep(50);}
                }
                using(lease) {
                    string lockIdentity=Identity(lease,true);Ordinary(state);
                    if(Attributes(state).HasValue)primary=ReadPort(state,data);
                    else {
                        primary=NewPort();string stage=state+".new-"+Guid.NewGuid().ToString("N");
                        Ordinary(stage);byte[] bytes=new UTF8Encoding(false).GetBytes(Json.Serialize(new Dictionary<string,object>{{"schema_version",1},{"product",PortProduct},{"data_directory",data},{"port",primary}})+"\n");
                        string identity,sha;
                        using(FileStream file=new FileStream(stage,FileMode.CreateNew,FileAccess.ReadWrite,FileShare.None)) {
                            file.Write(bytes,0,bytes.Length);file.Flush(true);identity=Identity(file,true);sha=Hash(file);
                        }
                        // Move never replaces existing state. A foreign or changed stage is retained for inspection.
                        Record candidate=ReadRecord(stage,true);
                        if(candidate.Identity!=identity || candidate.Sha!=sha)throw new IOException("A changed Web port stage was preserved.");
                        Ordinary(state);File.Move(stage,state);
                        Record committed=ReadRecord(state,true);
                        if(committed.Identity!=identity || committed.Sha!=sha)throw new IOException("A changed Web port record was preserved.");
                    }
                    if(Identity(lease,true)!=lockIdentity)throw new IOException("A changed Web port lock was preserved.");
                }
            }
            int? available=Available(primary);return available.HasValue?available.Value:NewPort();
        }

        private static int Run(string[] args) {
            bool defaultWeb=args.Length==0;
            if(defaultWeb)Console.WriteLine("Starting LIQUID-Agent. Checking the installed runtime...");
            Dictionary<string,object> config=Configuration();string executable=Assembly.GetExecutingAssembly().Location;
            string prefix=Full(Path.GetDirectoryName(executable)), parent=Path.GetDirectoryName(prefix);
            if(parent==null || !String.Equals(Path.GetFileName(prefix),"LIQUID-Agent",StringComparison.OrdinalIgnoreCase))throw new IOException("The launcher is outside its LIQUID-Agent directory.");
            string data=Full(Path.Combine(prefix,"Data")),temp=Full(Path.Combine(prefix,"Temp"));
            DirectoryRequired(prefix);DirectoryRequired(data);DirectoryRequired(temp);
            Dictionary<string,object> portable=ReadRecord(Path.Combine(prefix,".liquid-agent-portable.json"),false).Value;
            if(!Integer(portable,"schema_version",2) || Text(portable,"storage_layout")!="nested" ||
                Text(portable,"product")!=PortableProduct || !Same(Text(portable,"prefix"),prefix) ||
                !Same(Text(portable,"data_directory"),data) || !Same(Text(portable,"temp_directory"),temp) ||
                Text(portable,"build_id")!=Text(config,"build_id") || Text(portable,"native_sha256")!=Text(config,"native_sha256") ||
                Text(portable,"launcher_sha256")!=HashFile(executable))throw new IOException("The portable installation identity is invalid or changed.");
            string managed=Path.Combine(prefix,@"share\liquid-agent");DirectoryRequired(managed);
            Dictionary<string,object> owner=ReadRecord(Path.Combine(managed,".liquid-agent-owner.json"),false).Value;
            if(!Integer(owner,"schema_version",1) || Text(owner,"owner")!=NativeProduct || !Same(Text(owner,"prefix"),prefix) ||
                Text(owner,"platform")!=Text(config,"platform") || !Regex.IsMatch(Text(owner,"nonce"),"^[a-f0-9]{32}$"))throw new IOException("The native installation identity is invalid.");
            string build=ReadText(Path.Combine(managed,"current-version.txt"));
            if(build!=Text(config,"build_id") || !Regex.IsMatch(build,"^[A-Za-z0-9][A-Za-z0-9._+-]*$") ||
                !Same(ReadText(Path.Combine(managed,"data-directory.txt")),data))throw new IOException("The selected runtime or data directory changed.");
            string version=Path.Combine(managed,"versions",build),runtime=Path.Combine(version,"runtime"),native=Path.Combine(runtime,@"native\liquid-agent.exe");
            DirectoryRequired(version);DirectoryRequired(runtime);
            Dictionary<string,object> versionOwner=ReadRecord(Path.Combine(version,".liquid-agent-version-owner.json"),false).Value;
            string manifest=Path.Combine(version,"payload-manifest.json");
            if(Text(versionOwner,"package_id")!=NativeProduct || Text(versionOwner,"installation_nonce")!=Text(owner,"nonce") ||
                Text(versionOwner,"build_id")!=build || Text(versionOwner,"platform")!=Text(config,"platform") ||
                Text(versionOwner,"manifest_sha256")!=Text(config,"manifest_sha256") || HashFile(manifest)!=Text(config,"manifest_sha256"))
                throw new IOException("The installed runtime release binding changed.");
            Ordinary(native);
            using(FileStream pinned=new FileStream(native,FileMode.Open,FileAccess.Read,FileShare.Read)) {
                Identity(pinned,false);
                if(Hash(pinned)!=Text(config,"native_sha256"))throw new IOException("The accepted native executable changed.");
                List<string> forwarded=new List<string>(args);bool web=IsWeb(args);
                if(args.Length==0)forwarded.Add("web");
                if(web && !HasPort(args) && !Help(args)){
                    int port=WebPort(data);forwarded.Add("--port");forwarded.Add(port.ToString(System.Globalization.CultureInfo.InvariantCulture));
                    if(defaultWeb)Console.WriteLine("Preparing the Web workspace at http://127.0.0.1:"+port+"/. The browser will open when it is ready.");
                }
                ProcessStartInfo info=new ProcessStartInfo(native,Arguments(forwarded));
                info.UseShellExecute=false;info.CreateNoWindow=false;info.WorkingDirectory=Environment.CurrentDirectory;
                info.EnvironmentVariables["LIQUID_AGENT_RESOURCE_ROOT"]=runtime;
                info.EnvironmentVariables["LIQUID_AGENT_PACKAGED_ROOT"]=runtime;
                info.EnvironmentVariables["LIQUID_AGENT_PACKAGED"]="1";
                info.EnvironmentVariables["LIQUID_AGENT_USER_DATA_DIR"]=data;
                info.EnvironmentVariables["LIQUIDBIOPSY_CONFIG_DIR"]=data;
                info.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"]="1";
                info.EnvironmentVariables["PYTHONIOENCODING"]="utf-8";
                info.EnvironmentVariables["MPLBACKEND"]="Agg";
                info.EnvironmentVariables["MPLCONFIGDIR"]=Path.Combine(temp,"matplotlib-cache");
                info.EnvironmentVariables["TEMP"]=temp;info.EnvironmentVariables["TMP"]=temp;info.EnvironmentVariables["TMPDIR"]=temp;
                if(web)info.EnvironmentVariables["LIQUID_AGENT_EXIT_ON_PAGE_CLOSE"]="1";
                string codex=Path.Combine(runtime,@"tools\codex-vendor\bin\codex.exe");
                if(Attributes(codex).HasValue){Ordinary(codex);info.EnvironmentVariables["LIQUID_AGENT_CODEX_BIN"]=codex;}
                using(Process process=Process.Start(info)){
                    process.WaitForExit();
                    if(defaultWeb && process.ExitCode!=0)Console.Error.WriteLine("LIQUID-Agent stopped before normal completion (exit code "+process.ExitCode+"). See the error above.");
                    return process.ExitCode;
                }
            }
        }
        private static int Main(string[] args) {
            try{return Run(args);}
            catch(Exception error){Console.Error.WriteLine("LIQUID-Agent could not start: "+error.Message);return 1;}
        }
    }
}
