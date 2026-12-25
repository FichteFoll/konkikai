import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { formatFileFacts, roomCardModel, type RoomCardUser } from "./room-card.ts";

const FILE = "Example Show - 05.mkv";
const GIB = 1024 ** 3;

const self: RoomCardUser = {
  name: "you",
  file: FILE,
  file_size: 1.25 * GIB,
  file_duration: 1420,
  file_matches: true,
  size_matches: null,
  duration_matches: null,
  paused: false,
  is_self: true,
};

function peer(name: string, overrides: Partial<RoomCardUser> = {}): RoomCardUser {
  return {
    name,
    file: FILE,
    file_size: 1.25 * GIB,
    file_duration: 1420,
    file_matches: true,
    size_matches: true,
    duration_matches: true,
    paused: false,
    is_self: false,
    ...overrides,
  };
}

describe("roomCardModel shared", () => {
  it("shows your file with its facts in the host card", () => {
    const model = roomCardModel([peer("aki"), self], { showSharedFile: true });
    assert.deepEqual(model.shared, { file: FILE, duration: 1420, size: 1.25 * GIB });
  });

  it("omits your file in the remote card", () => {
    assert.equal(roomCardModel([self, peer("aki")], { showSharedFile: false }).shared, null);
  });

  it("omits it when you have no file", () => {
    const model = roomCardModel([{ ...self, file: "" }], { showSharedFile: true });
    assert.equal(model.shared, null);
  });
});

describe("roomCardModel chips", () => {
  it("has one chip per user in input order with their play state", () => {
    const model = roomCardModel(
      [self, peer("aki", { paused: true }), peer("ren", { paused: null }), peer("mio", { paused: undefined })],
      { showSharedFile: true },
    );
    assert.deepEqual(
      model.chips.map((c) => [c.name, c.isSelf, c.state]),
      [
        ["you", true, "playing"],
        ["aki", false, "paused"],
        ["ren", false, null],
        ["mio", false, null],
      ],
    );
  });

  it("notes a differing size only", () => {
    const [chip] = roomCardModel([peer("aki", { size_matches: false, file_size: 1.5 * GIB })], {
      showSharedFile: true,
    }).chips;
    assert.equal(chip!.note, "1.50 GiB");
    assert.equal(chip!.noteSize, 1.5 * GIB);
    assert.equal(chip!.noteDuration, null);
  });

  it("notes a differing length only", () => {
    const [chip] = roomCardModel([peer("aki", { duration_matches: false, file_duration: 1421 })], {
      showSharedFile: true,
    }).chips;
    assert.equal(chip!.note, "23:41");
    assert.equal(chip!.noteDuration, 1421);
    assert.equal(chip!.noteSize, null);
  });

  it("notes both a differing length and size", () => {
    const [chip] = roomCardModel(
      [peer("aki", { duration_matches: false, file_duration: 1421, size_matches: false, file_size: 1.5 * GIB })],
      { showSharedFile: true },
    ).chips;
    assert.equal(chip!.note, "23:41 · 1.50 GiB");
    assert.equal(chip!.noteDuration, 1421);
    assert.equal(chip!.noteSize, 1.5 * GIB);
  });

  it("has no note when nothing differs", () => {
    const [chip] = roomCardModel([peer("aki")], { showSharedFile: true }).chips;
    assert.equal(chip!.note, null);
    assert.equal(chip!.noteDuration, null);
    assert.equal(chip!.noteSize, null);
    assert.equal(chip!.otherFile, false);
  });

  it("has no note for a user with another file", () => {
    const [chip] = roomCardModel(
      [peer("ren", { file: "Other.mkv", file_matches: false, size_matches: false, duration_matches: false })],
      { showSharedFile: true },
    ).chips;
    assert.equal(chip!.otherFile, true);
    assert.equal(chip!.note, null);
    assert.equal(chip!.noteDuration, null);
    assert.equal(chip!.noteSize, null);
  });
});

describe("roomCardModel others", () => {
  const otherSelf: RoomCardUser = { ...self, file: "Mine.mkv", file_matches: false };
  const ren = peer("ren", { file: "Other.mkv", file_matches: false, file_duration: 1421, file_size: GIB });

  it("lists users with another file in input order", () => {
    const model = roomCardModel([peer("aki"), ren, peer("mio", { file: "Third.mkv", file_matches: false })], {
      showSharedFile: true,
    });
    assert.deepEqual(model.others, [
      { name: "ren", file: "Other.mkv", duration: 1421, size: GIB },
      { name: "mio", file: "Third.mkv", duration: 1420, size: 1.25 * GIB },
    ]);
  });

  it("skips your own file when it is shown as the shared file", () => {
    const model = roomCardModel([otherSelf, ren], { showSharedFile: true });
    assert.deepEqual(
      model.others.map((o) => o.name),
      ["ren"],
    );
  });

  it("lists your own file when no shared file is shown", () => {
    const model = roomCardModel([otherSelf, ren], { showSharedFile: false });
    assert.deepEqual(
      model.others.map((o) => o.name),
      ["you", "ren"],
    );
  });

  it("skips users without a file", () => {
    const model = roomCardModel([peer("aki", { file: null, file_matches: false })], { showSharedFile: true });
    assert.deepEqual(model.others, []);
  });
});

describe("roomCardModel unknown values", () => {
  it("ignores zero or missing lengths and sizes", () => {
    const model = roomCardModel(
      [
        { ...self, file_duration: 0, file_size: null },
        peer("aki", { duration_matches: false, file_duration: 0, size_matches: false, file_size: undefined }),
        peer("ren", { file: "Other.mkv", file_matches: false, file_duration: null, file_size: 0 }),
      ],
      { showSharedFile: true },
    );
    assert.deepEqual(model.shared, { file: FILE, duration: null, size: null });
    assert.equal(model.chips[1]!.note, null);
    assert.deepEqual(model.others, [{ name: "ren", file: "Other.mkv", duration: null, size: null }]);
  });
});

describe("formatFileFacts", () => {
  it("is empty without values", () => {
    assert.equal(formatFileFacts({ duration: null, size: null }), "");
  });

  it("shows a single known value", () => {
    assert.equal(formatFileFacts({ duration: 1420, size: null }), "23:40");
    assert.equal(formatFileFacts({ duration: null, size: 1.5 * GIB }), "1.50 GiB");
  });

  it("joins length and size", () => {
    assert.equal(formatFileFacts({ duration: 1420, size: 1.5 * GIB }), "23:40 · 1.50 GiB");
  });
});
