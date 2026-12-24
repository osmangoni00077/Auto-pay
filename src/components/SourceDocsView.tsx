import React, { useEffect, useState } from 'react';
import { Check, Copy, FileCode2, FolderTree } from 'lucide-react';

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

  return (
    <div className="space-y-6">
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
            <code className="font-mono">android_app/</code> only has the Connect screen (Server URL + 6-digit code). Incoming bKash/Nagad SMS are filtered locally and reported straight to your Python bot.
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
            <button
              type="button"
              onClick={copyContent}
              className="inline-flex items-center gap-1.5 px-3 py-1 text-xs font-medium bg-slate-800 hover:bg-slate-700 rounded-md text-slate-200 shrink-0"
            >
              {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
              {copied ? 'Copied' : 'Copy'}
            </button>
          </div>
          <pre className="p-4 text-xs font-mono overflow-x-auto max-h-[540px] leading-relaxed text-slate-200">
            {fileContent}
          </pre>
        </div>
      </div>
    </div>
  );
};
