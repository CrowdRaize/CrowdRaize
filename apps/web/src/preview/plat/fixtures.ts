export type Role = "founder" | "investor" | "engineer";
export type PreviewState =
  "default" | "loading" | "empty" | "error" | "offline";
export interface PreviewProps {
  role?: Role;
  state?: PreviewState;
  unreadCount?: number;
  aiBudgetPaused?: boolean;
}
export const previewNow = "2026-12-04T14:00:00.000Z";
export const pauseUntil = "December 5, 2026";
export const previewDateLabel = "Friday, December 4";
export const mockRequestId = "req_019a-7c82-e401";
export const people = {
  founder: {
    name: "Ayesha Khan",
    firstName: "Ayesha",
    initials: "AK",
    company: "Founder at Loom Labs",
  },
  investor: {
    name: "Omar Siddiqui",
    firstName: "Omar",
    initials: "OS",
    company: "Investor at Crescent Ventures",
  },
  engineer: {
    name: "Zain Ahmed",
    firstName: "Zain",
    initials: "ZA",
    company: "Automation engineer",
  },
};
export const navigation: Record<Role, { label: string; icon: string }[]> = {
  founder: [
    { label: "Overview", icon: "grid" },
    { label: "My startups", icon: "layers" },
    { label: "Deals", icon: "chat" },
    { label: "Contracts", icon: "file" },
    { label: "Mentorship", icon: "spark" },
    { label: "Agent marketplace", icon: "store" },
  ],
  investor: [
    { label: "Overview", icon: "grid" },
    { label: "Discover startups", icon: "compass" },
    { label: "My investments", icon: "chart" },
    { label: "Deals", icon: "chat" },
    { label: "Contracts", icon: "file" },
    { label: "Investor assistant", icon: "spark" },
    { label: "Agent marketplace", icon: "store" },
  ],
  engineer: [
    { label: "Overview", icon: "grid" },
    { label: "My agents", icon: "spark" },
    { label: "Earnings", icon: "chart" },
    { label: "Agent marketplace", icon: "store" },
  ],
};
export interface Notice {
  id: string;
  title: string;
  body: string;
  at: string;
  category: string;
  icon: string;
  unread: boolean;
}
export const notifications: Notice[] = [
  {
    id: "n01",
    title: "Your pitch is ready",
    body: "The latest pitch deck for Loom Labs is ready to review.",
    at: "2026-12-04T13:55:00.000Z",
    category: "Startups",
    icon: "spark",
    unread: true,
  },
  {
    id: "n02",
    title: "A new conversation has started",
    body: "Omar Siddiqui sent you a message about Loom Labs.",
    at: "2026-12-04T13:42:00.000Z",
    category: "Deals",
    icon: "chat",
    unread: true,
  },
  {
    id: "n03",
    title: "Milestone approved",
    body: "Your product discovery milestone has been approved.",
    at: "2026-12-04T12:40:00.000Z",
    category: "Contracts",
    icon: "check",
    unread: true,
  },
  {
    id: "n04",
    title: "Your identity is verified",
    body: "Your verification is complete. You’re ready for the next step.",
    at: "2026-12-04T11:00:00.000Z",
    category: "Account",
    icon: "shield",
    unread: true,
  },
  {
    id: "n05",
    title: "Signature requested",
    body: "Review and sign the subscription agreement for Loom Labs.",
    at: "2026-12-04T09:00:00.000Z",
    category: "Contracts",
    icon: "pen",
    unread: false,
  },
  {
    id: "n06",
    title: "Payment received",
    body: "A payment of $5,000.00 has been recorded for your campaign.",
    at: "2026-12-03T16:30:00.000Z",
    category: "Payments",
    icon: "wallet",
    unread: false,
  },
  {
    id: "n07",
    title: "Your weekly progress is here",
    body: "Your connected workspace has a new progress summary.",
    at: "2026-12-03T10:00:00.000Z",
    category: "Progress",
    icon: "chart",
    unread: false,
  },
  {
    id: "n08",
    title: "A fresh perspective",
    body: "Your startup mentor has saved your next steps.",
    at: "2026-12-02T12:30:00.000Z",
    category: "Mentorship",
    icon: "spark",
    unread: false,
  },
  {
    id: "n09",
    title: "Agent listing approved",
    body: "Your Outreach Studio listing has been approved.",
    at: "2026-12-02T09:00:00.000Z",
    category: "Marketplace",
    icon: "store",
    unread: false,
  },
  {
    id: "n10",
    title: "Welcome to CrowdRaise",
    body: "Good ideas deserve a great place to grow. Welcome aboard.",
    at: "2026-12-01T08:00:00.000Z",
    category: "Account",
    icon: "leaf",
    unread: false,
  },
];
export const categories = [
  "Account & security",
  "Verification",
  "Startups & pitches",
  "Deals & messages",
  "Contracts & signatures",
  "Payments & distributions",
  "Progress & integrations",
  "Mentorship",
  "Marketplace",
  "System",
];
export const preferenceRows = [
  {
    id: "login",
    category: 0,
    title: "Security alerts",
    description: "Sign-ins, password changes and account activity.",
    mandatory: true,
    channels: [true, true, false],
  },
  {
    id: "verify",
    category: 1,
    title: "Verification updates",
    description: "Identity review and accreditation status.",
    mandatory: true,
    channels: [true, true, true],
  },
  {
    id: "pitch",
    category: 2,
    title: "Pitch & document updates",
    description: "Generated documents and publishing activity.",
    mandatory: false,
    channels: [true, true, false],
  },
  {
    id: "message",
    category: 3,
    title: "New messages & offers",
    description: "Conversations and updates to your deals.",
    mandatory: false,
    channels: [true, true, true],
  },
  {
    id: "contract",
    category: 4,
    title: "Contract updates",
    description: "Signature requests, deadlines and status changes.",
    mandatory: true,
    channels: [true, true, true],
  },
  {
    id: "payment",
    category: 5,
    title: "Financial updates",
    description: "Payments, releases, refunds and distributions.",
    mandatory: true,
    channels: [true, true, true],
  },
  {
    id: "progress",
    category: 6,
    title: "Workspace progress",
    description: "Milestones and updates from connected tools.",
    mandatory: false,
    channels: [true, true, true],
  },
  {
    id: "mentor",
    category: 7,
    title: "Mentor updates",
    description: "New guidance and saved action items.",
    mandatory: false,
    channels: [true, true, false],
  },
  {
    id: "market",
    category: 8,
    title: "Agent activity",
    description: "Listing reviews, purchases and completed runs.",
    mandatory: false,
    channels: [true, true, true],
  },
  {
    id: "system",
    category: 9,
    title: "Platform updates",
    description: "Service announcements and availability.",
    mandatory: false,
    channels: [true, true, false],
  },
];
export const screenLinks = [
  {
    slug: "app-shell",
    id: "PLAT-S01",
    name: "App shell",
    description: "A calm home for every ambition.",
    icon: "grid",
  },
  {
    slug: "notification-bell",
    id: "COMPONENT",
    name: "Notification bell",
    description: "The right update, at the right moment.",
    icon: "bell",
  },
  {
    slug: "notifications",
    id: "PLAT-S02",
    name: "Notifications",
    description: "Everything that moves your work forward.",
    icon: "layers",
  },
  {
    slug: "notification-preferences",
    id: "PLAT-S03",
    name: "Notification preferences",
    description: "Stay informed, on your own terms.",
    icon: "sliders",
  },
  {
    slug: "error-pages",
    id: "PLAT-S04",
    name: "Error pages",
    description: "Thoughtful guidance when plans change.",
    icon: "compass",
  },
];
export function relativeTime(at: string) {
  const minutes = Math.floor((Date.parse(previewNow) - Date.parse(at)) / 60000);
  return minutes < 60
    ? `${minutes}m ago`
    : minutes < 1440
      ? `${Math.floor(minutes / 60)}h ago`
      : `${Math.floor(minutes / 1440)}d ago`;
}
