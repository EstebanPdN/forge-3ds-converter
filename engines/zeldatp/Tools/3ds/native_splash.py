"""Six-stage native coverage window for the additive water column."""

SOURCE='046b1d8e9e5e09071f78589187a3cff20198adf70e487d3c64cac4f78891199a'


def program(source):
    if tuple(source['states']['alpha'][:5])!=(6,40,0,3,150):
        raise ValueError('Unexpected water column alpha range')
    def stage(rgb='replace', color=('previous',), alpha='replace', coverage=('previous',),
              operands=('color','color','color'), aops=('alpha','alpha','alpha'),
              c=0xffffffff, bindings=(0,0,0,0), scale=0, gain=0):
        return dict(rgb_function=rgb,rgb=list(color)+['primary']*(3-len(color)),
                    alpha_function=alpha,alpha=list(coverage)+['primary']*(3-len(coverage)),
                    rgb_operand=list(operands),alpha_operand=list(aops),constant=c,
                    constant_bindings=list(bindings),rgb_scale=scale,alpha_scale=gain)
    stages=[
        stage('multiplyAdd',('constant','primary','constant'),'modulate',('texture0','constant'),
              ('red','color','green'),c=0xff002080,bindings=(0,0,0,20),scale=2),
        stage('modulate',('previous','constant'),'modulate',('texture1','constant'),bindings=(9,10,11,8)),
        stage(alpha='addSigned',coverage=('buffer','previous')),
        # RGB from stage one is in the buffer. Keep A/4 in red while
        # building a mask that grows by 32 for each step above 150.
        stage('modulate',('previous','constant'),'subtract',('previous','constant'),
              ('alpha','red','color'),c=0x96000040,gain=2),
        stage(alpha='add',coverage=('previous','previous'),gain=2),
        stage(color=('buffer',),alpha='subtract',coverage=('previous','previous'),
              aops=('red','alpha','alpha'),gain=2),
    ]
    bindings=[dict(image=source['textures'][i],coordinate=i,projective=False,
                   source_generator=source['generators'][i]) for i in range(2)]
    return stages,bindings
