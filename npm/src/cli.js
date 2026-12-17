import {makeRpc} from "./rpc.js";
import {makeReplayRpc, ReplayMissError} from "./replay.js";
import {PUBLIC_RPC} from "./networks.js";

const COMMANDS = [
  "doctor", "preflight", "size", "probe", "scan", "budget", "verify", "watch",
  "gas", "check-proof", "explain", "send", "audit",
];
const PYTHON_ONLY = new Set(["send", "verify", "scan"]);

function globalOptions(argv) {
  const commandArgs = [];
  let rpcMode = "public";
  let replay;
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--rpc") rpcMode = argv[++i];
    else if (argv[i] === "--replay") replay = argv[++i];
    else commandArgs.push(argv[i]);
  }
  return {commandArgs, rpcMode, replay};
}

export async function main(argv, io, deps = {}) {
  if (!argv.length) {
    io.err(`gasreef: a command is required. Commands: ${COMMANDS.join(", ")}\n`);
    return 2;
  }
  if (argv.includes("--help") || argv.includes("-h")) {
    io.out(`Usage: gasreef [--rpc public|env] [--replay DIR] <command>\nCommands: ${COMMANDS.join(", ")}\nsend, verify and scan stay in Python because they need keys.\n`);
    return 0;
  }
  if (argv.includes("--version")) {
    io.out("0.4.3\n");
    return 0;
  }
  const global = globalOptions(argv);
  const [command, ...args] = global.commandArgs;
  if (!COMMANDS.includes(command)) {
    const reason = "unknown command";
    io.err(`gasreef: ${reason}. Commands: ${COMMANDS.join(", ")}\n`);
    return 2;
  }
  if (PYTHON_ONLY.has(command)) {
    io.err(`gasreef: ${command} is available in the Python package only\n`);
    return 2;
  }
  if (global.rpcMode !== "public" && global.rpcMode !== "env") {
    io.err("gasreef: --rpc expects public or env\n");
    return 2;
  }
  const env = io.env || {};
  const rpcUrl = global.rpcMode === "env" ? env.GASREEF_RPC_URL : PUBLIC_RPC;
  if (global.rpcMode === "env" && !rpcUrl) {
    io.err("gasreef: GASREEF_RPC_URL is not set\n");
    return 1;
  }
  const rpc = deps.rpc || io.rpc || (global.replay
    ? makeReplayRpc(global.replay)
    : makeRpc(rpcUrl, deps.rpcOptions));
  const commandIo = {...io, rpc, env, replay: global.replay};
  try {
    const module = await import(`./commands/${command}.js`);
    return await module.run(args, commandIo);
  } catch (error) {
    if (error instanceof ReplayMissError) {
      io.err(`gasreef: ${error.message}\n`);
      return 2;
    }
    if (error?.name === "RpcError") {
      io.err(`gasreef: RPC error: ${error.message}\n`);
      return ["preflight", "size"].includes(command) ? 4 : 1;
    }
    io.err(`gasreef: ${error?.message || error}\n`);
    return 1;
  }
}

export {COMMANDS};
