interface ChevronProps {
  open?: boolean
}

export function Chevron({ open = true }: ChevronProps) {
  return (
    <svg className={`chevron ${open ? '' : 'chevron--closed'}`} viewBox="0 0 20 20" aria-hidden="true">
      <path d="m4 7 6 6 6-6" />
    </svg>
  )
}

export function UserAvatar() {
  return (
    <svg className="user-avatar" viewBox="0 0 52 52" aria-hidden="true">
      <circle cx="26" cy="26" r="25" fill="white" />
      <circle cx="26" cy="21" r="9" fill="currentColor" />
      <path d="M5 43c3-11 12-17 21-17s18 6 21 17v9H5Z" fill="currentColor" />
    </svg>
  )
}
