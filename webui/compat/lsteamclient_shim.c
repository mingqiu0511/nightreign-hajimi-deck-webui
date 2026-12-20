/*
 * Optional x86_64 PE forwarding DLL. Install ONLY in ~/HajimiDeck/compat/ESL.
 * MSVC: cl /LD /O1 lsteamclient_shim.c /link /OUT:lsteamclient.dll
 * MinGW: x86_64-w64-mingw32-gcc -shared -Os -o lsteamclient.dll lsteamclient_shim.c
 * Use PE forwarders to preserve the original ABI, including all callback types.
 * The native steamclient64.dll is mounted alongside this file in the LAN namespace.
 */
#ifdef _MSC_VER
# define FORWARD(name) __pragma(comment(linker, "/export:" #name "=steamclient64." #name))
#else
# define FORWARD(name) __asm__(".section .drectve\n.ascii \" -export:" #name "=steamclient64." #name "\"\n.text");
#endif

FORWARD(Steam_TerminateGameConnection)
FORWARD(Steam_InitiateGameConnection)
FORWARD(CreateInterface)
FORWARD(Steam_BConnected)
FORWARD(Steam_BLoggedOn)
FORWARD(Steam_CreateSteamPipe)
FORWARD(Steam_BReleaseSteamPipe)
FORWARD(Steam_ConnectToGlobalUser)
FORWARD(Steam_CreateGlobalUser)
FORWARD(Steam_CreateLocalUser)
FORWARD(Steam_ReleaseUser)
FORWARD(Steam_BGetCallback)
FORWARD(Steam_FreeLastCallback)
FORWARD(Steam_GetAPICallResult)
FORWARD(Steam_ReleaseThreadLocalMemory)
FORWARD(Steam_IsKnownInterface)
FORWARD(Steam_NotifyMissingInterface)
FORWARD(Steam_SetLocalIPBinding)
FORWARD(Steam_LogOn)
FORWARD(Steam_LogOff)
FORWARD(Steam_GetGSHandle)
FORWARD(Steam_GSBLoggedOn)
FORWARD(Steam_GSLogOff)
FORWARD(Steam_GSLogOn)
FORWARD(Steam_GSSetServerType)
FORWARD(Steam_GSGetSteam2GetEncryptionKeyToSendToNewClient)
FORWARD(Steam_GSRemoveUserConnect)
FORWARD(Steam_GSSetSpawnCount)
FORWARD(Steam_GSSendSteam3UserConnect)
FORWARD(Steam_GSSendUserStatusResponse)
FORWARD(Steam_GSUpdateStatus)
FORWARD(Steam_GSSendSteam2UserConnect)
FORWARD(Steam_GSSendUserDisconnect)
FORWARD(Steam_GSGetSteamID)
FORWARD(Steam_GSBSecure)
