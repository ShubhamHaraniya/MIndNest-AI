"use client";

import { ArrowRight, Plus, Users } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Dialog, HelpLink } from "@/shared/components/interactive";
import { PILL_OUTLINE, PILL_YELLOW } from "@/shared/fx/soft";
import { Rich } from "@/shared/fx/vc";
import { MyInvitations } from "@/features/groups/components/invitations";
import { SkeletonText } from "@/shared/ui/primitives";
import { Alert, Button, Field } from "@/shared/components/ui";
import { useT } from "@/shared/i18n/client";
import { api } from "@/shared/lib/api";
import { errorMessage } from "@/shared/lib/errors";
import type { Group } from "@/shared/lib/types";

const textareaClass = "w-full rounded-xl clay-inset px-3 py-2 text-sm placeholder:text-muted";

export function LibraryHub() {
  const t = useT();
  const router = useRouter();
  const [groups, setGroups] = useState<Group[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);

  const load = useCallback(async () => {
    try {
      setGroups(await api<Group[]>("/groups"));
      setError(null);
    } catch (caught) {
      setError(errorMessage(caught, t));
    }
  }, [t]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4">
        <div className="min-w-0">
          <h1 className="font-display text-[34px] leading-[1.1] sm:text-[42px] [text-wrap:balance]">
            <Rich text={t("lib2.title")} underline />
          </h1>
          <p className="mt-2 max-w-[58ch] text-[15px] leading-relaxed text-[var(--vc-text)]">{t("lib.intro")}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <HelpLink section="groups" />
          <button type="button" className={PILL_YELLOW} onClick={() => setCreateOpen(true)}>
            <Plus className="h-4 w-4" aria-hidden />
            {t("lib.create.button")}
          </button>
        </div>
      </header>

      {error ? <Alert>{error}</Alert> : null}

      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_21rem]">
        <div className="min-w-0">
          {groups === null ? (
            error ? null : <SkeletonText lines={4} className="py-4" />
          ) : groups.length === 0 ? (
            <div className="grid place-items-center gap-4 rounded-[32px] bg-[var(--vc-soft)] px-6 py-16 text-center">
              <span className="grid h-14 w-14 place-items-center rounded-full bg-[var(--vc-sun2)] text-[var(--vc-ink)]">
                <Users className="h-6 w-6" aria-hidden />
              </span>
              <p className="mx-auto max-w-[44ch] text-[15px] text-[var(--vc-text)]">{t("lib.empty")}</p>
              <button type="button" className={PILL_YELLOW} onClick={() => setCreateOpen(true)}>
                {t("lib.create.button")}
              </button>
            </div>
          ) : (
            <ul className="grid gap-5 sm:grid-cols-2">
              {groups.map((group, index) => (
                <GroupCard key={group.id} group={group} tint={index} />
              ))}
            </ul>
          )}
        </div>

        <aside aria-label={t("lib2.rail")} className="min-w-0 space-y-5">
          <MyInvitations onChanged={() => void load()} />
          <JoinCard onDone={(id) => router.push(`/library/${id}`)} />
          <section className="rounded-[32px] bg-[var(--vc-soft)] p-5 sm:p-6">
            <h2 className="font-display text-[18px] leading-tight">{t("lib2.how.title")}</h2>
            <ol className="mt-3 space-y-2.5 text-[13.5px] leading-snug text-[var(--vc-text)]">
              {(["lib2.how.1", "lib2.how.2", "lib2.how.3"] as const).map((key, index) => (
                <li key={key} className="flex gap-3">
                  <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-[var(--vc-sun2)] text-[12px] font-bold text-[var(--vc-ink)]">{index + 1}</span>
                  <span>{t(key)}</span>
                </li>
              ))}
            </ol>
          </section>
        </aside>
      </div>

      <CreateDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onDone={(id) => {
          setCreateOpen(false);
          router.push(`/library/${id}`);
        }}
      />
    </div>
  );
}

const COVER = ["var(--vc-lav)", "var(--vc-sun2)", "var(--vc-lav2)", "var(--vc-soft)"];

/** One group as a cover card: a coloured top with the big initial, then name, description and counts. */
function GroupCard({ group, tint }: { group: Group; tint: number }) {
  const t = useT();
  const cover = COVER[tint % COVER.length];
  return (
    <li className="group relative flex flex-col overflow-hidden rounded-[32px] bg-white ring-1 ring-[var(--vc-lav)] transition-transform hover:-translate-y-1">
      <Link href={`/library/${group.id}`} className="absolute inset-0 z-10 rounded-[32px]" aria-label={group.name} />
      <div className="relative flex h-28 items-end justify-between px-5 pb-4" style={{ background: cover }}>
        <span aria-hidden className="font-display grid h-16 w-16 place-items-center rounded-full bg-white text-[30px] text-[var(--vc-primary)] shadow-[0_6px_0_rgba(16,23,49,0.08)]">
          {group.name.trim().charAt(0).toUpperCase() || "?"}
        </span>
        <span className="rounded-full bg-white/80 px-3 py-1 text-[12px] font-bold text-[var(--vc-primary)]">{t(`lib.role.${group.role}`)}</span>
      </div>
      <div className="flex flex-1 flex-col gap-2 p-5">
        <h3 className="font-display break-words text-[19px] leading-tight">{group.name}</h3>
        {group.description ? <p className="line-clamp-2 text-[13.5px] text-[var(--vc-text)]">{group.description}</p> : null}
        <p className="mt-auto flex items-center justify-between gap-3 pt-3 text-[13px] text-[var(--vc-text)]">
          <span className="flex items-center gap-1.5">
            <Users className="h-4 w-4" aria-hidden />
            {t("lib.card.members", { count: group.member_count })} · {t("lib.card.files", { count: group.item_count })}
          </span>
          <ArrowRight className="h-4 w-4 text-[var(--vc-primary)] transition-transform group-hover:translate-x-0.5 rtl:rotate-180" aria-hidden />
        </p>
      </div>
    </li>
  );
}

/** Joining with a code, right on the page instead of in a pop-up. */
function JoinCard({ onDone }: { onDone: (id: string) => void }) {
  const t = useT();
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const group = await api<Group>("/groups/join", { method: "POST", body: { code } });
      setCode("");
      onDone(group.id);
    } catch (caught) {
      setError(errorMessage(caught, t));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={(event) => void submit(event)} className="rounded-[32px] bg-[var(--vc-lav)] p-5 sm:p-6">
      <h2 className="font-display text-[18px] leading-tight">{t("lib.join.title")}</h2>
      <p className="mt-1 text-[13px] text-[var(--vc-text)]">{t("lib.join.hint")}</p>
      {error ? <p role="alert" className="mt-3 text-[13px] text-danger">{error}</p> : null}
      <label htmlFor="join-code" className="sr-only">
        {t("lib.join.code")}
      </label>
      <input
        id="join-code"
        value={code}
        onChange={(event) => setCode(event.target.value)}
        maxLength={40}
        autoComplete="off"
        autoCapitalize="characters"
        spellCheck={false}
        placeholder={t("lib.join.code")}
        className="mt-3 h-11 w-full rounded-full border-2 border-white bg-white px-4 text-[14px] outline-none focus:border-[var(--vc-primary)]"
      />
      <button type="submit" disabled={busy || code.trim().length < 10} className={`${PILL_OUTLINE} mt-3 w-full justify-center`}>
        {t("lib.join.submit")}
      </button>
    </form>
  );
}

function CreateDialog({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: (id: string) => void }) {
  const t = useT();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const group = await api<Group>("/groups", { method: "POST", body: { name, description } });
      setName("");
      setDescription("");
      onDone(group.id);
    } catch (caught) {
      setError(errorMessage(caught, t));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onClose={onClose} title={t("lib.create.title")}>
      <form onSubmit={(event) => void submit(event)} className="space-y-4">
        {error ? <Alert>{error}</Alert> : null}
        <Field
          label={t("lib.create.name")}
          hint={t("lib.create.name_hint")}
          value={name}
          onChange={(event) => setName(event.target.value)}
          maxLength={80}
          minLength={2}
          required
        />
        <div>
          <label htmlFor="group-description" className="mb-1.5 block text-sm font-medium">
            {t("lib.create.description")}
          </label>
          <textarea
            id="group-description"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            maxLength={300}
            rows={3}
            className={textareaClass}
          />
        </div>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" loading={busy} disabled={name.trim().length < 2}>
            {t("lib.create.submit")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
