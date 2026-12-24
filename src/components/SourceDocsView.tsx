import React, { useEffect, useState } from 'react';
import { Check, Copy, Download, FileCode2, FolderTree } from 'lucide-react';

export const SourceDocsView: React.FC = () => {
  const [files, setFiles] = useState<string[]>([]);
  const [selectedFile, setSelectedFile] = useState<string>('');
  const [fileContent, setFileContent] = useState<string>('');
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    void fetch('/api/source/tree')
      .then((r) => r.json())
      .then((json) => {
        const list = (json.files ?? []) as string[];
        setFiles(list);
        const preferred = list.find((f) => f === 'telegram_bot/bot.py') ?? list[0] ?? '';
        setSelectedFile(preferred);
      });
  }, []);

  useEffect(() => {
    if (!selectedFile) return;
    void fetch(`/api/source/file?path=${encodeURIComponent(selectedFile)}`)
      .then((r) => r.json())
      .then((json) => setFileContent(json.content ?? ''));
  }, [selectedFile]);

  const copyContent = () => {
    void navigator.clipboard.writeText(fileContent);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  const triggerDownload = (filename: string, content: string) => {
    const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  };

  const downloadPath = async (relPath: string) => {
    if (relPath === selectedFile && fileContent) {
      triggerDownload(relPath.split('/').pop() || 'file.txt', fileContent);
      return;
    }
    const res = await fetch(`/api/source/file?path=${encodeURIComponent(relPath)}`);
    if (!res.ok) return;
    const json = await res.json();
    if (typeof json.content === 'string') {
      triggerDownload(relPath.split('/').pop() || 'file.txt', json.content);
    }
  };

  return (
    <div className="space-y-6">
      <div className="bg-white border border-slate-200 rounded-xl p-5 flex flex-col md:flex-row md:items-center md:justify-between gap-4">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">Download Telegram Bot Files (2 Files)</h2>
          <p className="text-xs text-slate-600 mt-1">
            Upload <code className="font-mono">bot.py</code> and <code className="font-mono">requirements.txt</code> to your Python host, set <code className="font-mono">TELEGRAM_BOT_TOKEN</code>, and run <code className="font-mono">python bot.py</code>.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => void downloadPath('telegram_bot/bot.py')}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold bg-emerald-600 hover:bg-emerald-700 text-white rounded-lg transition-colors"
          >
            <Download className="w-3.5 h-3.5" />
            Download bot.py
          </button>
          <button
            type="button"
            onClick={() => void downloadPath('telegram_bot/requirements.txt')}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold bg-slate-900 hover:bg-slate-800 text-white rounded-lg transition-colors"
          >
            <Download className="w-3.5 h-3.5" />
            Download requirements.txt
          </button>
        </div>
      </div>

      <div className="bg-white border border-slate-200 rounded-xl p-5 grid grid-cols-1 md:grid-cols-3 gap-5 text-xs">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">1. Python Telegram Bot + API (2 Files)</h3>
          <p className="text-slate-600 mt-1 leading-relaxed">
            Host <code className="font-mono">telegram_bot/bot.py</code> + <code className="font-mono">requirements.txt</code>. It runs the aiogram 3 6-button Telegram Control Panel, FastAPI API, SQLite DB, and instant SMS alerts in one process.
          </p>
        </div>
        <div>
          <h3 className="text-sm font-semibold text-slate-900">2. Android Connect App + GitHub APK</h3>
          <p className="text-slate-600 mt-1 leading-relaxed">
            <code className="font-mono">android_app/</code> only has the Connect screen (Connect Key). Incoming bKash/Nagad SMS are filtered locally and reported straight to your Python bot.
          </p>
        </div>
        <div>
          <h3 className="text-sm font-semibold text-slate-900">3. No Webpage in Production</h3>
          <p className="text-slate-600 mt-1 leading-relaxed">
            Your hosted <code className="font-mono">bot.py</code> serves zero webpages—only <code className="font-mono">/api/v1/*</code> and <code className="font-mono">/api/android/*</code> endpoints. Everything is controlled from Telegram Bot.
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        <div className="lg:col-span-4 bg-white border border-slate-200 rounded-xl p-4 space-y-3">
          <div className="flex items-center gap-2 text-xs font-semibold text-slate-900">
            <FolderTree className="w-4 h-4 text-slate-600" />
            Project Files
          </div>
          <div className="max-h-[540px] overflow-y-auto divide-y divide-slate-100 border border-slate-200 rounded-lg">
            {files.map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => setSelectedFile(f)}
                className={`w-full text-left px-3 py-2 text-xs font-mono transition-colors ${
                  selectedFile === f ? 'bg-emerald-50 text-emerald-900 font-semibold' : 'text-slate-700 hover:bg-slate-50'
                }`}
              >
                {f}
              </button>
            ))}
          </div>
        </div>

        <div className="lg:col-span-8 bg-slate-900 text-slate-100 rounded-xl overflow-hidden border border-slate-800">
          <div className="px-4 py-3 border-b border-slate-800 flex items-center justify-between gap-2">
            <div className="inline-flex items-center gap-2 text-xs font-mono text-slate-300 truncate">
              <FileCode2 className="w-4 h-4 text-emerald-400 shrink-0" />
              <span className="truncate">{selectedFile || 'Select a file'}</span>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {selectedFile && (
                <button
                  type="button"
                  onClick={() => void downloadPath(selectedFile)}
                  className="inline-flex items-center gap-1.5 px-3 py-1 text-xs font-medium bg-emerald-700 hover:bg-emerald-600 rounded-md text-white"
                >
                  <Download className="w-3.5 h-3.5" />
                  Download
                </button>
              )}
              <button
                type="button"
                onClick={copyContent}
                className="inline-flex items-center gap-1.5 px-3 py-1 text-xs font-medium bg-slate-800 hover:bg-slate-700 rounded-md text-slate-200"
              >
                {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                {copied ? 'Copied' : 'Copy'}
              </button>
            </div>
          </div>
          <pre className="p-4 text-xs font-mono overflow-x-auto max-h-[540px] leading-relaxed text-slate-200">
            {fileContent}
          </pre>
        </div>
      </div>
    </div>
  );
};
