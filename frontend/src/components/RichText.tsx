import React from "react";

/** Minimal safe rich-text renderer: supports **bold**, line breaks and "- " bullets. */
export function RichText({ text, className = "" }: { text: string; className?: string }) {
  const lines = String(text || "").split("\n");
  return (
    <div className={`rich-text ${className}`}>
      {lines.map((line, idx) => {
        const bullet = line.trimStart().startsWith("· ") || line.trimStart().startsWith("- ");
        const content = bullet ? line.trimStart().slice(2) : line;
        const parts = content.split(/(\*\*[^*]+\*\*)/g);
        const nodes = parts.map((part, i) => {
          if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
            return <strong key={i}>{part.slice(2, -2)}</strong>;
          }
          return <React.Fragment key={i}>{part}</React.Fragment>;
        });
        if (!line.trim()) return <div key={idx} className="rich-space" />;
        return bullet ? (
          <div key={idx} className="rich-li"><span className="rich-dot">·</span><span>{nodes}</span></div>
        ) : (
          <div key={idx} className="rich-line">{nodes}</div>
        );
      })}
    </div>
  );
}
