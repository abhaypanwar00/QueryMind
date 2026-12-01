import RowMenu from './RowMenu.jsx'

// The ⋯ button on a chat: Pin or Unpin, Rename, Share (copies its link), export (Markdown or PDF), Delete.
export default function ChatMenu({ chat, onPin, onRename, onShare, onExport, onDelete, className = '' }) {
  return (
    <RowMenu
      label={`Options for chat: ${chat.title}`}
      menuLabel={`Options for ${chat.title}`}
      className={className}
      items={[
        { icon: 'pin', label: chat.pinned ? 'Unpin' : 'Pin', onSelect: onPin },
        { icon: 'edit', label: 'Rename', onSelect: onRename },
        ...(onShare ? [{ icon: 'share', label: 'Share', onSelect: onShare }] : []),
        ...(onExport
          ? [
              { icon: 'download', label: 'Download as Markdown', onSelect: () => onExport('markdown') },
              { icon: 'printer', label: 'Print as PDF', onSelect: () => onExport('pdf') },
            ]
          : []),
        { icon: 'trash', label: 'Delete', onSelect: onDelete, danger: true },
      ]}
    />
  )
}
