' TC lightmap chatter fix (CHATTER-1012.md). Script-only, no re-bake. Tested on build017 (home-server, Vulkan + GL).
' Install in the table sidecar .vbs:
'   1. Paste the block below at module level (e.g. after the VLM helper subs).
'   2. Replace the one-line Sub VLMXY (the "Sub VLMXY(arr, x, y) : Dim p : For Each p In arr : p.X = x ..." line) with the one below.
'   3. Call LMPullInit once after every init write to the LMs (VLMInitXf / VLMPos / VLMTrans), e.g. just before "TCReady = True".
'
' Why: LMs (add_blend, no depth write, LEQUAL) only pass the depth test while their depth is bit-identical to their own BM's.
' Any arithmetic difference between the BM and LM shader pipelines fails ~half the pixels -> black chatter. A homothety about
' the eye moves every LM surface toward the camera along its own view ray (no screen shift), whatever the surface orientation.
' A Z lift does not: it leaves vertical surfaces at the same depth but breaks the bit-exactness (that is the user's +0.1 result).

' Dims, not Consts: module-level code runs top to bottom, and VLMXY is already called during init (before this block runs).
Dim LMPullOn, LMPullEps, LMPullEX, LMPullEY, LMPullEZ     ' LMPullOn stays Empty (False) until LMPullInit
Sub LMPullInit
    Dim e, s
    LMPullEps = 0.00001                                   ' 1e-5 x eye distance (~0.03 VPU). 2e-6 too small, 1e-4 leaks LMs through thin parts
    s = 1 - LMPullEps
    If Table1.ShowDT Then
        LMPullEX = 476 : LMPullEY = 3700 : LMPullEZ = 2935    ' desktop view (tested: ffix1e-5 / fprobefix1e-5)
    Else
        LMPullEX = 476 : LMPullEY = 1600 : LMPullEZ = 3760    ' cabinet / FS view (tested: cpfcab)
    End If
    For Each e In BG_Lightmap
        e.Size_X = e.Size_X * s : e.Size_Y = e.Size_Y * s : e.Size_Z = e.Size_Z * s
        e.X = s * e.X + LMPullEps * LMPullEX : e.Y = s * e.Y + LMPullEps * LMPullEY : e.Z = s * e.Z + LMPullEps * LMPullEZ
    Next
    LMPullOn = True
End Sub

Sub VLMXY(arr, x, y)    ' chatter fix: lightmaps keep the LMPullInit homothety when the script moves them (rotating disc, lift spring)
    Dim p
    For Each p In arr
        If LMPullOn And Left(p.Name, 3) = "LM_" Then
            p.X = x - LMPullEps * (x - LMPullEX) : p.Y = y - LMPullEps * (y - LMPullEY)
        Else
            p.X = x : p.Y = y
        End If
    Next
End Sub
' Rotation writes (RotZ/ObjRotZ/RotX) keep the homothety by construction. TransX/Y/Z writes (targets, rollovers) are left
' unscaled: error = eps x offset < 1e-4 VPU, far below the ~0.03 VPU margin.
